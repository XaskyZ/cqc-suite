"""Console tab 'league': judges run the league season. All rules live in league.services; views only call them."""
from datetime import datetime, timedelta

from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.shortcuts import get_object_or_404, redirect
from django.urls import path, reverse
from django.utils import timezone

from league import roster, services
from league import season as season_svc
from django.db.models import Prefetch
from league.models import League, LeagueMatch, LeaguePlayer, LeagueTeam, LobbyGame, MatchEvent, RescheduleRequest, Season
from .common import console_view, render_tab

S = LeagueMatch.Status


def _errors(exc):
    return exc.messages if isinstance(exc, ValidationError) else [str(exc)]


def _when(value, required=True):
    value = (value or "").strip()
    if not value:
        if required:
            raise ValidationError("Укажите дату и время.")
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%dT%H:%M").replace(tzinfo=services.league_tz())
    except ValueError:
        raise ValidationError("Неверный формат даты и времени.")


def _int(value):
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        raise ValidationError("Неверное число.")


def _match(request):
    return get_object_or_404(LeagueMatch, pk=request.POST.get("match_id") or 0)


def _do_time(request):
    match = services.set_time(_match(request), request.user, _when(request.POST.get("when"), required=False))
    messages.success(request, f"Время матча «{match}» сохранено.")


def _do_result(request):
    score = request.POST.get("score", "")
    if score not in ("2:0", "1:1", "0:2"):
        raise ValidationError("Счёт BO2: 2:0, 1:1 или 0:2.")
    home, away = (int(v) for v in score.split(":"))
    match = services.judge_result(_match(request), request.user, home, away, request.POST.get("note", ""))
    messages.success(request, f"Результат записан: {match.score_home}:{match.score_away}.")


def _do_forfeit(request):
    services.forfeit(_match(request), request.user, _int(request.POST.get("winner")), request.POST.get("reason", ""))
    messages.success(request, "Техническое поражение записано (2:0).")


def _do_double(request):
    services.double_forfeit(_match(request), request.user, request.POST.get("reason", ""))
    messages.success(request, "Двойное техническое поражение записано (0:2).")


def _do_reopen(request):
    services.reopen(_match(request), request.user, request.POST.get("reason", ""))
    messages.success(request, "Матч снова открыт.")


def _do_reschedule(request):
    req = get_object_or_404(RescheduleRequest, pk=request.POST.get("req_id") or 0)
    approve = request.POST.get("decision") == "approve"
    when = _when(request.POST.get("when"), required=False) if approve else None
    services.decide_reschedule(req, request.user, approve, when)
    messages.success(request, "Перенос одобрен." if approve else "Перенос отклонён.")


def _do_declined(request):
    req = get_object_or_404(RescheduleRequest, pk=request.POST.get("req_id") or 0)
    forfeit = request.POST.get("decision") == "forfeit"
    services.review_declined(req, request.user, forfeit, request.POST.get("reason", ""))
    messages.success(request, "Техническое поражение записано (2:0)." if forfeit else "Матч остаётся по расписанию.")


def _team(request):
    return get_object_or_404(LeagueTeam, pk=request.POST.get("team_id") or 0)


def _do_team(request):
    post = request.POST
    roster.edit_team(_team(request), request.user, captain_discord_id=post.get("captain_discord_id", ""),
                     captain_name=post.get("captain_name", ""), emoji=post.get("emoji", ""))
    messages.success(request, "Команда сохранена.")


def _do_player(request):
    post = request.POST
    roster.save_player(_team(request), request.user, player_id=_int(post["player_id"]) if post.get("player_id") else None,
                       nickname=post.get("nickname", ""), role=post.get("role", ""),
                       discord_id=post.get("discord_id", ""), stars=post.get("stars", ""))
    messages.success(request, "Игрок сохранён.")


def _do_player_delete(request):
    player = get_object_or_404(LeaguePlayer, pk=request.POST.get("player_id") or 0)
    roster.remove_player(player, request.user)
    messages.success(request, "Игрок удалён из состава.")


def _do_move(request):
    team = roster.move_team(_team(request), request.user, request.POST.get("tier", ""))
    messages.success(request, f"{team.name} теперь в {team.league.get_tier_display()}.")


def _do_decider(request):
    league = get_object_or_404(League, pk=request.POST.get("league_id") or 0)
    season_svc.record_decider(league, request.user, _int(request.POST.get("winner")), _int(request.POST.get("loser")),
                              request.POST.get("note", ""))
    messages.success(request, "Решающая карта записана.")


def _do_close_season(request):
    league = get_object_or_404(League.objects.select_related("season"), pk=request.POST.get("league_id") or 0)
    season_svc.close_season(league.season, request.user)
    messages.success(request, "Сезон завершён. Таблицы и чемпионы зафиксированы.")


def _do_stream(request):
    league = get_object_or_404(League.objects.select_related("season"), pk=request.POST.get("league_id") or 0)
    season = season_svc.set_stream(league.season, request.user, request.POST.get("stream_url", ""))
    messages.success(request, "Ссылка на трансляцию сохранена." if season.stream_url else "Баннер трансляции убран.")


def _do_start_season(request):
    league = get_object_or_404(League.objects.select_related("season"), pk=request.POST.get("league_id") or 0)
    moves = {}
    for key, value in request.POST.items():
        if key.startswith("move_") and key[5:].isdigit():
            moves[int(key[5:])] = value
    new = season_svc.start_season(league.season, request.user, request.POST.get("name", ""), moves)
    messages.success(request, f"{new.name} открыт. Создайте расписание в каждой лиге.")


def _do_schedule(request):
    league = get_object_or_404(League, pk=request.POST.get("league_id") or 0)
    try:
        day = datetime.strptime(request.POST.get("first_day", ""), "%Y-%m-%d").date()
        at = datetime.strptime(request.POST.get("at", ""), "%H:%M").time()
    except ValueError:
        raise ValidationError("Укажите первый игровой день и время.")
    weekdays = [int(v) for v in request.POST.getlist("weekdays") if v.isdigit() and int(v) < 7] or list(League.TIER_DAYS.get(league.tier, ()))
    if not weekdays:
        raise ValidationError("Отметьте хотя бы один игровой день недели.")
    count = services.generate_schedule(league, request.user, first_day=day, weekdays=weekdays, at=at)
    messages.success(request, f"Расписание создано: матчей {count}.")


ACTIONS = {"time": _do_time, "result": _do_result, "forfeit": _do_forfeit, "double": _do_double,
           "reopen": _do_reopen, "reschedule": _do_reschedule, "declined": _do_declined, "schedule": _do_schedule,
           "team": _do_team, "player": _do_player, "player_delete": _do_player_delete, "move": _do_move,
           "decider": _do_decider, "close_season": _do_close_season, "start_season": _do_start_season,
           "stream": _do_stream}


def _local(value, tz):
    return value.astimezone(tz) if value else None


def _queue(league, tz, now):
    matches = list(league.matches.select_related("home", "away", "league").prefetch_related(
        Prefetch("events", queryset=MatchEvent.objects.select_related("actor"))))
    items = {"disputed": [], "reschedules": [], "declined": [], "overdue": [], "soon": [], "reported": []}
    for m in matches:
        m.local = _local(m.scheduled_at, tz)
        if m.status == S.DISPUTED:
            items["disputed"].append(m)
        elif m.status == S.REPORTED and m.reported_at:
            m.window_end = _local(m.reported_at + services.DISPUTE_WINDOW, tz)
            items["reported"].append(m)
        elif m.status == S.SCHEDULED and m.scheduled_at and services.overdue_at(m) <= now:
            m.both_ready = bool(m.ready_home_at and m.ready_away_at)
            m.auto_at = _local(services.auto_forfeit_at(m), tz)
            items["overdue"].append(m)
        elif (m.status == S.SCHEDULED and m.scheduled_at and now <= m.scheduled_at <= now + timedelta(minutes=30)
              and not (m.ready_home_at and m.ready_away_at)):
            items["soon"].append(m)
    pending = [RescheduleRequest.Status.PENDING, RescheduleRequest.Status.AGREED]
    for req in RescheduleRequest.objects.filter(match__league=league, status__in=pending).select_related(
            "match__home", "match__away", "requested_by"):
        req.local = _local(req.proposed_at, tz)
        req.no_opp_captain = req.status == RescheduleRequest.Status.PENDING and services.opponent_has_no_captain(req)
        req.input_value = req.local.strftime("%Y-%m-%dT%H:%M")
        items["reschedules"].append(req)
    for req in RescheduleRequest.objects.filter(match__league=league, declined_by_opponent=True, judge_reviewed_at=None,
                                                match__status=S.SCHEDULED).select_related("match__home", "match__away", "requested_by"):
        req.local = _local(req.proposed_at, tz)
        items["declined"].append(req)
    return matches, items


@console_view(judge=True)
def index(request):
    season = Season.objects.filter(is_active=True).order_by("-created_at").first() or Season.objects.order_by("-created_at").first()
    leagues = list(League.objects.filter(season=season)) if season else []
    wanted = request.GET.get("league") or request.POST.get("league_id") or ""
    league = next((l for l in leagues if str(l.pk) == wanted or l.tier == wanted), None) or (leagues[0] if leagues else None)
    if request.method == "POST":
        action = ACTIONS.get(request.POST.get("action"))
        try:
            if not action:
                raise ValidationError("Неизвестное действие.")
            action(request)
        except (ValidationError, PermissionDenied) as exc:
            for text in _errors(exc):
                messages.error(request, text)
        url = reverse("console_league")
        return redirect(f"{url}?league={league.pk}" if league else url)
    tz = services.league_tz()
    season_state = season_svc.state(season) if season and not season.closed_at else None
    next_moves = season_svc.suggestions(season) if season and season.closed_at and not Season.objects.filter(is_active=True).exists() else None
    ctx = {"season": season, "leagues": leagues, "league": league, "weekdays": list(enumerate(services.WEEKDAYS)), "league_days": League.TIER_DAYS.get(league.tier, ()) if league else (),
           "season_state": season_state, "next_moves": next_moves, "tier_choices": season_svc.TIERS,
           "decider_teams": [r.team for r in services.standings(league, use_deciders=False) if r.needs_decider]
                             if league and (season_state or {}).get("ties", {}).get(league.tier) else [],
           "queue": None, "tours": [], "teams": [], "table": [], "has_results": False, "has_events": False}
    if league:
        matches, queue = _queue(league, tz, timezone.now())
        games = {}
        for g in LobbyGame.objects.filter(match__league=league):
            games.setdefault(g.match_id, []).append(g)
        tours = {}
        for m in matches:
            m.input_value = m.local.strftime("%Y-%m-%dT%H:%M") if m.local else ""
            m.recent = list(m.events.all())[:4]
            m.lobby_games = games.get(m.pk, [])
            m.open = not m.is_finished
            tours.setdefault(m.tour, []).append(m)
        queue["count"] = sum(len(v) for k, v in queue.items() if k != "reported")
        ctx.update(queue=queue, tours=sorted(tours.items()), has_results=any(m.status != S.SCHEDULED for m in matches),
                   has_events=any(m.events.all() for m in matches),
                   table=services.standings(league), teams=list(league.teams.select_related("captain").prefetch_related("players").order_by("name")),
                   roles=LeaguePlayer.Role.choices, tiers=[l for l in leagues if l.pk != league.pk])
    return render_tab(request, "league", "arena/console/league.html", ctx)


urlpatterns = [path("", index, name="console_league")]
