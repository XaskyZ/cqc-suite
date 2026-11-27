# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
from datetime import datetime

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.views.decorators.cache import never_cache
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from arena.roles import can_manage_matches

from . import identity, services
from .models import LeagueMatch, RescheduleRequest
from .views_public import points_text

S = LeagueMatch.Status
RS = RescheduleRequest.Status


def _err(request, exc):
    if isinstance(exc, ValidationError):
        for m in exc.messages:
            messages.error(request, m)
    else:
        messages.error(request, str(exc) or "Действие недоступно.")


def _safe_next(request):
    target = request.POST.get("next") or request.GET.get("next") or ""
    ok = target.startswith("/") and not target.startswith("//") and "\\" not in target and url_has_allowed_host_and_scheme(
        target, allowed_hosts={request.get_host()}, require_https=request.is_secure())
    return target if ok else ""


def _back(team_id=None):
    url = "/league/my/"
    return redirect(f"{url}?team={team_id}" if team_id else url)


def _match_card(match, team, now, tz):
    opp = match.opponent(team)
    side = match.side(team)
    other = "away" if side == "home" else "home"
    reqs = list(match.reschedules.all())
    active = [r for r in reqs if r.status in (RS.PENDING, RS.AGREED)]
    req = active[0] if active else None
    lineup = getattr(match, f"lineup_{side}") or []
    reported = match.status == S.REPORTED
    left = None
    if reported and match.reported_at:
        left = match.reported_at + services.DISPUTE_WINDOW - now
        if left.total_seconds() < 0:
            left = None
    mine = match.reported_by_id == team.pk
    scheduled_at = match.scheduled_at
    result_line = ""
    if match.status == S.FORFEIT:
        won = (match.score_home if side == "home" else match.score_away) > (match.score_away if side == "home" else match.score_home)
        result_line = ("Техническая победа " if won else "Техническое поражение ") +             f"{match.score_home if side == 'home' else match.score_away}:{match.score_away if side == 'home' else match.score_home}"
    elif match.status == S.DOUBLE_FORFEIT:
        result_line = "Двойное техническое поражение: 0:2 обеим командам, очков нет"
    return {
        "result_line": result_line,
        "can_report": scheduled_at is None or now >= scheduled_at - services.REPORT_EARLY,
        "ready_open": scheduled_at is None or now >= services.ready_opens_at(match),
        "ready_opens": timezone.localtime(services.ready_opens_at(match), tz) if scheduled_at else None,
        "report_blocked": not getattr(match, f"ready_{side}_at") or len(lineup) != 5,
        "window_end": timezone.localtime(match.reported_at + services.DISPUTE_WINDOW, tz) if match.reported_at else None,
        "m": match,
        "opp": opp,
        "side": side,
        "when": timezone.localtime(match.scheduled_at, tz) if match.scheduled_at else None,
        "ready_me": bool(getattr(match, f"ready_{side}_at")),
        "ready_opp": bool(getattr(match, f"ready_{other}_at")),
        "lineup": lineup,
        "scheduled": match.status == S.SCHEDULED,
        "reported_by_me": reported and mine,
        "reported_by_opp": reported and not mine,
        "disputed": match.status == S.DISPUTED,
        "dispute_open": left is not None or not match.reported_at,
        "left_minutes": int(left.total_seconds() // 60) if left is not None else None,
        "my_score": match.score_home if side == "home" else match.score_away,
        "opp_score": match.score_away if side == "home" else match.score_home,
        "req": req,
        "req_mine": bool(req and req.requested_by_id == team.pk),
        "req_incoming": bool(req and req.status == RS.PENDING and req.requested_by_id != team.pk),
        "req_when": timezone.localtime(req.proposed_at, tz) if req else None,
        "req_when_text": f"{timezone.localtime(req.proposed_at, tz):%d.%m %H:%M}" if req else "",
    }


@login_required
def my(request):
    teams = list(identity.captain_teams(request.user))
    if not teams:
        return render(request, "league/my.html", {"no_team": True})
    team = teams[0]
    wanted = request.GET.get("team")
    if wanted and wanted.isdigit():
        team = next((t for t in teams if t.pk == int(wanted)), team)
    tz = services.league_tz()
    now = timezone.now()
    tour_states = list(team.league.matches.values_list("tour", "status"))
    open_tours = [t for t, st in tour_states if st not in LeagueMatch.FINISHED]
    current_tour = min(open_tours) if open_tours else None
    matches = list(
        team.league.matches.filter(Q(home=team) | Q(away=team))
        .select_related("home", "away").prefetch_related("reschedules")
    )
    cards = [_match_card(m, team, now, tz) for m in matches]
    open_cards = [c for c in cards if not c["m"].is_finished]
    # the card that needs attention first: reported/disputed, else the next scheduled one
    attention = next((c for c in open_cards if c["m"].status in (S.REPORTED, S.DISPUTED) or c["req_incoming"]), None)
    next_sched = next((c for c in open_cards if c["scheduled"]), None)
    current = attention or next_sched
    # the next scheduled match keeps its actions even when another match holds the attention card
    second = next_sched if attention and next_sched and next_sched["m"].pk != attention["m"].pk else None
    rows = services.standings(team.league)
    place = next((i for i, r in enumerate(rows, 1) if r.team.pk == team.pk), None)
    mine = rows[place - 1] if place else None
    resting = current_tour is not None and not any(m.tour == current_tour for m in matches)
    target = None
    if place and place > 1:
        target = {"gap": points_text(rows[place - 2].points - mine.points), "name": rows[place - 2].team.name}
    players = list(team.players.all())
    return render(request, "league/my.html", {
        "team": team, "teams": teams, "cards": cards, "current": current, "second": second, "tz_caption": services.tz_caption(),
        "players": players, "place": place, "mine": mine, "target": target,
        "rows_count": len(rows), "resting": resting, "current_tour": current_tour, "weekdays": services.WEEKDAYS,
    })


@login_required
@require_POST
def match_action(request, match_id, action):
    match = get_object_or_404(LeagueMatch.objects.select_related("home", "away"), pk=match_id)
    judge = action == "lobby" and can_manage_matches(request.user)
    team = services.team_of_captain(request.user, match)
    if not team and not judge:
        raise PermissionDenied("Это может сделать только капитан команды из этого матча.")
    post = request.POST
    try:
        if action == "ready":
            services.set_ready(match, request.user)
            messages.success(request, "Готовность подтверждена.")
        elif action == "lineup":
            services.set_lineup(match, request.user, [p for p in post.getlist("players") if p.isdigit()])
            messages.success(request, "Состав на матч сохранён.")
        elif action == "report":
            services.report(match, request.user, post.get("outcome", ""), post.get("evidence_url", ""))
            messages.success(request, "Результат отправлен. Соперник может оспорить его в течение 2 часов.")
        elif action == "lobby":
            made = services.create_lobby(match, request.user)
            messages.success(request, "Лобби создано. Нажмите «Войти в лобби» с телефона, на котором установлена игра."
                             if made else "Лобби уже создано и ещё не сыграно. Нажмите «Войти в лобби».")
        elif action == "accept":
            services.accept_report(match, request.user)
            messages.success(request, "Результат подтверждён.")
        elif action == "dispute":
            services.dispute(match, request.user, post.get("reason", ""))
            messages.success(request, "Результат оспорен, судья рассмотрит спор.")
        elif action == "reschedule":
            raw = post.get("proposed_at", "")
            try:
                naive = datetime.strptime(raw, "%Y-%m-%dT%H:%M")
            except ValueError:
                raise ValidationError("Укажите новое время переноса.")
            proposed = naive.replace(tzinfo=services.league_tz())
            services.request_reschedule(match, request.user, proposed, post.get("note", ""))
            messages.success(request, "Запрос на перенос отправлен сопернику.")
        else:
            raise Http404
    except (ValidationError, PermissionDenied) as exc:
        _err(request, exc)
    if judge and not team:
        return redirect(_safe_next(request) or "/console/league/")
    return _back(team.pk)


@login_required
@require_POST
def reschedule_answer(request, req_id, answer):
    if answer not in ("agree", "decline"):
        raise Http404
    req = get_object_or_404(RescheduleRequest.objects.select_related("match__home", "match__away"), pk=req_id)
    team = services.team_of_captain(request.user, req.match)
    if not team:
        raise PermissionDenied("Это может сделать только капитан команды из этого матча.")
    try:
        services.answer_reschedule(req, request.user, answer == "agree")
        messages.success(request, "Вы согласились на перенос. Теперь его утверждает судья." if answer == "agree"
                         else "Вы отказались от переноса.")
    except (ValidationError, PermissionDenied) as exc:
        _err(request, exc)
    return _back(team.pk)


@login_required
def claim(request, token):
    from .models import LeagueTeam
    team = LeagueTeam.objects.filter(claim_token=token).select_related("league", "league__season").first()
    if not team:
        # the link rotates after a claim: show the current captain a friendly page instead of "invalid"
        own = identity.captain_teams(request.user).first() if request.user.is_authenticated else None
        if own:
            return render(request, "league/claim.html", {"used": own.name})
        return render(request, "league/claim.html", {"bad": True}, status=404)
    problem = identity.claim_problem(request.user, team)
    if request.method == "POST" and team.league.season.is_active:
        try:
            team = identity.claim_captain(request.user, token)
        except ValidationError as exc:
            problem = ("blocked", " ".join(exc.messages))
        else:
            messages.success(request, f"Вы капитан команды «{team.name}».")
            return _back(team.pk)
    return render(request, "league/claim.html", {
        "team_name": team.name, "tier": team.league.get_tier_display(),
        "problem": problem[1] if problem else "", "already": bool(problem and problem[0] == "already"),
    })


@never_cache
@login_required
def lobby_open(request, match_id):
    """Redirect to the current MLBB lobby link (it changes as the lobby moves on, so it is never stored)."""
    match = get_object_or_404(LeagueMatch.objects.select_related("home", "away", "league__season"), pk=match_id)
    try:
        return redirect(services.lobby_link(match, request.user))
    except (ValidationError, PermissionDenied) as exc:
        _err(request, exc)
    team = services.team_of_captain(request.user, match)
    if not team and can_manage_matches(request.user):
        return redirect(_safe_next(request) or "/console/league/")
    return _back(team.pk if team else None)
