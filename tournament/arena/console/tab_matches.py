# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
"""Console tab 'matches' — match-day board built on match_services and bracket."""
import hashlib
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect
from django.urls import path, reverse
from django.utils import timezone

from .. import bracket, bracket_tree, match_services, mlbb_lobby, services
from ..models import Match, MatchReport, Payment, Team
from .common import console_view, get_tournament, render_tab


def _tz(tournament):
    try:
        return ZoneInfo(tournament.timezone_name) if tournament and tournament.timezone_name else timezone.get_current_timezone()
    except Exception:
        return timezone.get_current_timezone()


def _errors(exc):
    return exc.messages if isinstance(exc, ValidationError) else [str(exc)]


def _int(value):
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        raise ValidationError("Счёт должен состоять из неотрицательных целых чисел.")


def revision(match):
    """Opaque token of the match state the organizer was looking at."""
    raw = "|".join(str(v) for v in (match.team_a_id, match.team_b_id, match.started_at, match.completed_at,
                                    match.score_a, match.score_b, match.scheduled_at, match.winner_id))
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def _plural(n):
    if n % 10 == 1 and n % 100 != 11:
        return "матч"
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return "матча"
    return "матчей"


def _do_result(request, tournament):
    match = get_object_or_404(Match, pk=request.POST.get("match_id"), tournament=tournament)
    if request.POST.get("revision") != revision(match):
        raise ValidationError("Матч изменился с момента открытия страницы. Обновите страницу и проверьте данные.")
    if MatchReport.objects.filter(match=match, status=MatchReport.Status.PENDING).exists() and request.POST.get("force") != "on":
        raise ValidationError("По матчу есть необработанные обращения. Рассмотрите их или отметьте «всё равно записать».")
    bracket.record_result(match, _int(request.POST.get("score_a")), _int(request.POST.get("score_b")), request.user)
    messages.success(request, f"Результат матча {match.key} записан.")


def _do_report(request, tournament):
    report = get_object_or_404(MatchReport, pk=request.POST.get("report_id"), match__tournament=tournament)
    reason = request.POST.get("reason", "")
    decision = request.POST.get("decision")
    if decision == "accept":
        if report.reported_score_a is None or report.reported_score_b is None:
            raise ValidationError("В обращении нет счёта.")
        if request.POST.get("revision") != revision(report.match):
            raise ValidationError("Матч изменился с момента открытия страницы. Обновите страницу.")
        with transaction.atomic():
            bracket.record_result(report.match, report.reported_score_a, report.reported_score_b, request.user)
            match_services.review_report(report, request.user, status=MatchReport.Status.RESOLVED, reason=reason)
        messages.success(request, f"Счёт принят, результат матча {report.match.key} записан.")
        return
    status = MatchReport.Status.RESOLVED if decision == "resolve" else MatchReport.Status.REJECTED if decision == "reject" else None
    match_services.review_report(report, request.user, status=status, reason=reason)
    messages.success(request, "Обращение рассмотрено.")


def _note_deadline(request, match):
    note = getattr(match, "deadline_note", "")
    if note:
        messages.info(request, note)


def _do_lobby(request, tournament):
    match = get_object_or_404(Match, pk=request.POST.get("match_id"), tournament=tournament)
    match = match_services.update_match_details(match, request.user, scheduled_at=match.scheduled_at,
                                        ready_deadline=match.ready_deadline, lobby_details=request.POST.get("lobby_details", ""))
    messages.success(request, f"Лобби матча {match.key} сохранено, капитаны уведомлены.")
    _note_deadline(request, match)


def _do_lobby_round(request, tournament):
    try:
        bracket_name, round_no = request.POST.get("round", "").split(":")
        round_no = int(round_no)
    except ValueError:
        raise ValidationError("Выберите раунд.")
    matches = list(tournament.matches.filter(bracket=bracket_name, round=round_no, active=True,
                                             started_at__isnull=True, completed_at__isnull=True))
    if not matches:
        raise ValidationError("В этом раунде нет матчей.")
    with transaction.atomic():
        for match in matches:
            try:
                match = match_services.update_match_details(match, request.user, scheduled_at=match.scheduled_at,
                                                    ready_deadline=match.ready_deadline, lobby_details=request.POST.get("lobby_details", ""))
                _note_deadline(request, match)
            except ValidationError as exc:
                raise ValidationError(f"{match.key}: " + " ".join(exc.messages))
    messages.success(request, f"Лобби сохранено для {len(matches)} {_plural(len(matches))}.")


def _do_reset(request, tournament):
    if request.POST.get("confirm") != "on":
        raise ValidationError("Подтвердите сброс сетки.")
    count = bracket.reset_bracket(tournament, request.user, request.POST.get("reason", ""))
    messages.success(request, f"Сетка сброшена (удалено: {count} {_plural(count)}). Проведите жеребьёвку заново.")


def _do_replace(request, tournament):
    try:
        match_id, old_id = (int(x) for x in request.POST.get("slot", "").split(":"))
    except ValueError:
        raise ValidationError("Выберите заменяемую команду.")
    match = get_object_or_404(Match, pk=match_id, tournament=tournament)
    new_team = get_object_or_404(Team, pk=request.POST.get("new_team") or 0, tournament=tournament)
    bracket.replace_team(match, old_id, new_team, request.user, request.POST.get("reason", ""))
    messages.success(request, f"В матче {match.key} команда заменена на {new_team.name}.")


def _do_start(request, tournament):
    match = get_object_or_404(Match, pk=request.POST.get("match_id"), tournament=tournament)
    match_services.start_match(match, request.user)
    messages.success(request, f"Матч {match.key} начат.")


def _do_bulk(request, tournament):
    try:
        bracket_name, round_no = request.POST.get("round", "").split(":")
        round_no = int(round_no)
        interval = int(request.POST.get("interval", ""))
        tz = _tz(tournament)
        start = datetime.strptime(request.POST.get("start", ""), "%Y-%m-%dT%H:%M").replace(tzinfo=tz)
    except (TypeError, ValueError):
        raise ValidationError("Укажите раунд, время начала и интервал в минутах.")
    if interval < 0 or interval > 24 * 60:
        raise ValidationError("Интервал: от 0 до 1440 минут.")
    matches = list(tournament.matches.filter(bracket=bracket_name, round=round_no, active=True,
                                             started_at__isnull=True, completed_at__isnull=True).order_by("index", "pk"))
    if not matches:
        raise ValidationError("В этом раунде нет матчей для планирования.")
    done = 0
    with transaction.atomic():
        for number, match in enumerate(matches):
            try:
                match = match_services.update_match_details(
                    match, request.user, scheduled_at=start + timedelta(minutes=interval * number),
                    ready_deadline=match.ready_deadline, lobby_details=match.lobby_details)
                _note_deadline(request, match)
                done += 1
            except ValidationError as exc:
                raise ValidationError(f"{match.key}: " + " ".join(exc.messages))
    messages.success(request, f"Расписание обновлено: {done} {_plural(done)}.")


def _do_build(request, tournament):
    """Bracket builder: admit a submitted team in one click, or build the bracket from the ticked teams."""
    if request.POST.get("admit"):
        team = get_object_or_404(Team, pk=request.POST.get("admit"), tournament=tournament)
        try:
            services.admit_with_fees(team, request.user)
        except ValidationError as exc:
            raise ValidationError([f"{team.name}: {text}" for text in exc.messages])
        messages.success(request, f"{team.name}: взносы подтверждены, команда допущена.")
        return
    if request.POST.get("take"):
        team = get_object_or_404(Team, pk=request.POST.get("take"), tournament=tournament)
        try:
            services.admit_outside_registration(team, request.user)
        except ValidationError as exc:
            raise ValidationError([f"{team.name}: {text}" for text in exc.messages])
        messages.success(request, f"{team.name}: принята вне регистрации, взносы подтверждены, команда допущена.")
        return
    ids = [int(value) for value in request.POST.getlist("teams") if value.isdigit()]
    if len(ids) < 2:
        raise ValidationError("Отметьте минимум две допущенные команды.")
    manual = request.POST.get("order") == "manual"
    if manual:
        def seed(pk):
            value = request.POST.get(f"seed_{pk}", "").strip()
            return int(value) if value.isdigit() and int(value) > 0 else 10_000
        ids = sorted(ids, key=lambda pk: (seed(pk), ids.index(pk)))
    services.generate_bracket(tournament, request.user, team_ids=ids, shuffle=not manual)
    messages.success(request, f"Сетка сформирована: команд {len(ids)}, " + ("посев по номерам." if manual else "случайная жеребьёвка.")
                     + " Регистрация закрыта. Назначьте время матчам.")


def _do_limit(request, tournament):
    services.set_team_limit(tournament, request.user, request.POST.get("max_teams"))
    messages.success(request, "Лимит команд сохранён.")


def _do_substitute(request, tournament):
    new_team = get_object_or_404(Team, pk=request.POST.get("new_team") or 0, tournament=tournament)
    old_id = request.POST.get("old_team", "")
    bracket.substitute_team(tournament, int(old_id) if old_id.isdigit() else 0, new_team, request.user, request.POST.get("reason", ""))
    messages.success(request, f"Команда {new_team.name} поставлена в сетку.")


def _builder(tournament):
    """Rows for the bracket builder: who can be taken and what is missing for the others."""
    rows = []
    for team in tournament.teams.exclude(status=Team.Status.REJECTED).order_by("created_at", "pk"):
        players = list(team.participants.filter(active=True).select_related("payment"))
        main = sum(not p.is_reserve for p in players)
        due = [p for p in players if p.payment.required]
        paid = sum(p.payment.status == Payment.Status.CONFIRMED for p in due)
        row = {"team": team, "main": main, "paid": paid, "due": len(due), "ready": team.status == Team.Status.CONFIRMED,
               "can_admit": team.status == Team.Status.PENDING,
               "can_take": team.status == Team.Status.DRAFT and main == tournament.roster_size, "note": ""}
        if team.status == Team.Status.PENDING:
            row["note"] = "взносы подтверждены не у всех" if paid < len(due) else "ждёт допуска"
        elif team.status == Team.Status.DRAFT:
            row["note"] = "капитан не подал команду" if main == tournament.roster_size else f"состав {main} из {tournament.roster_size}, команда не подана"
        elif not team.checked_in_at and tournament.checkin_opens_at:
            row["note"] = "чек-ин отметится автоматически"
        rows.append(row)
    return rows


def _do_lobby_test(request, tournament):
    """A trial lobby that belongs to no match: lets the organizer check the service from a phone."""
    request.session["lobby_test_id"] = mlbb_lobby.create(f"CQC test {timezone.localtime():%d.%m %H:%M}")
    messages.success(request, "Тестовое лобби создано. Нажмите «Войти в тестовое лобби» с телефона, на котором установлена игра.")


def _lobby_test(request):
    lobby_id = request.session.get("lobby_test_id")
    if not lobby_id:
        return None
    try:
        state = mlbb_lobby.current(lobby_id)
    except ValidationError:
        return {"text": "состояние сейчас недоступно", "joinable": True}
    text = mlbb_lobby.STATUS_TEXT.get(state["status"], "лобби закрыто") if state["open"] else "лобби закрыто"
    if state["status"] == "result":
        text += f" (убийства: синие {state['blue_kills']}, красные {state['red_kills']})"
    return {"text": text, "joinable": state["open"] and bool(state["url"]) and state["status"] in ("create", "room"),
            "share": request.build_absolute_uri(reverse("console_matches_lobby_test") + f"?id={lobby_id}")}


@console_view
def lobby_test_open(request):
    shared = request.GET.get("id", "")
    if mlbb_lobby.ID_RE.match(shared):  # a second organizer opens the same trial lobby from a shared link
        request.session["lobby_test_id"] = shared
    try:
        state = mlbb_lobby.current(request.session.get("lobby_test_id", ""))
        if not state["open"] or not state["url"] or state["status"] in ("battle", "result"):
            raise ValidationError("Тестовое лобби уже закрыто. Создайте новое.")
    except ValidationError as exc:
        for text in exc.messages:
            messages.error(request, text)
        return redirect("console_matches")
    return redirect(state["url"])


ACTIONS = {"result": _do_result, "start": _do_start, "bulk": _do_bulk, "report": _do_report, "lobby": _do_lobby,
           "lobby_round": _do_lobby_round, "reset": _do_reset, "replace": _do_replace, "lobby_test": _do_lobby_test,
           "build": _do_build, "substitute": _do_substitute, "limit": _do_limit}


@console_view
def index(request):
    tournament = get_tournament()
    if request.method == "POST" and tournament:
        action = ACTIONS.get(request.POST.get("action"))
        try:
            if not action:
                raise ValidationError("Неизвестное действие.")
            action(request, tournament)
        except (ValidationError, PermissionDenied) as exc:
            for text in _errors(exc):
                messages.error(request, text)
        return redirect("console_matches")
    groups = {"live": [], "ready": [], "waiting": [], "done": []}
    builder, bracket_teams, outside_teams = [], [], []
    rounds = []
    eligible = 0
    confirmed = 0
    excluded = []
    reports = []
    reset_blockers = []
    slots = []
    spare_teams = []
    if tournament:
        tz = _tz(tournament)
        matches = list(tournament.matches.select_related("team_a", "team_b", "winner").order_by("pk"))
        seen = set()
        reports = list(MatchReport.objects.filter(match__tournament=tournament, status=MatchReport.Status.PENDING)
                       .select_related("match", "team").order_by("created_at"))
        pending_by_match = {}
        for r in reports:
            r.rev = revision(r.match)
            r.can_accept = r.reported_score_a is not None and r.reported_score_b is not None and not r.match.completed_at
            pending_by_match[r.match_id] = pending_by_match.get(r.match_id, 0) + 1
        for m in matches:
            m.local_time = m.scheduled_at.astimezone(tz) if m.scheduled_at else None
            m.rev = revision(m)
            m.pending_reports = pending_by_match.get(m.pk, 0)
            m.label = m.get_bracket_display() + f", раунд {m.round}"
            if m.completed_at:
                if m.resolution in (Match.Resolution.BYE, Match.Resolution.EMPTY):
                    continue
                groups["done"].append(m)
            elif not m.active:
                continue
            elif m.started_at:
                m.playable = True
                groups["live"].append(m)
            elif m.team_a_id and m.team_b_id:
                m.playable = True
                groups["ready"].append(m)
                m.can_start = bool(m.ready_a_at and m.ready_b_at)
            else:
                groups["waiting"].append(m)
            if m.active and not m.completed_at and not m.started_at and (m.bracket, m.round) not in seen:
                seen.add((m.bracket, m.round))
                rounds.append({"value": f"{m.bracket}:{m.round}", "label": m.label})
        if not matches:
            qs = tournament.teams.filter(status=Team.Status.CONFIRMED)
            if tournament.checkin_opens_at:
                qs = qs.filter(checked_in_at__isnull=False)
            eligible = qs.count()
            confirmed_qs = tournament.teams.filter(status=Team.Status.CONFIRMED)
            confirmed = confirmed_qs.count()
            excluded = list(confirmed_qs.filter(checked_in_at__isnull=True).order_by("name")) if tournament.checkin_opens_at else []
        has_bracket = bool(matches)
        if not matches:
            builder = _builder(tournament)
        if matches:
            reset_blockers = bracket.reset_blockers(tournament)
            playing = {tid for m in matches for tid in (m.team_a_id, m.team_b_id) if tid}
            bracket_teams = list(tournament.teams.filter(pk__in=playing).order_by("name"))
            outside_teams = list(tournament.teams.exclude(pk__in=playing).exclude(status=Team.Status.REJECTED).order_by("name"))
            in_bracket = {tid for m in matches for tid in (m.team_a_id, m.team_b_id) if tid}
            spare_teams = list(tournament.teams.filter(status=Team.Status.CONFIRMED).exclude(pk__in=in_bracket).order_by("name"))
            for m in matches:
                if m.source_a_id is None and m.source_b_id is None and m.active and not m.completed_at and not m.started_at:
                    for team in (m.team_a, m.team_b):
                        if team:
                            slots.append({"value": f"{m.pk}:{team.pk}", "label": f"{m.key}: {team.name}"})
    else:
        has_bracket = False
    tree = bracket_tree.build(matches, lambda m: reverse("match_detail", args=[m.pk])) if tournament and matches else None
    return render_tab(request, "matches", "arena/console/matches.html", {
        "tree": tree, "lobby_test": _lobby_test(request), "builder": builder, "limit_choices": (2, 4, 8, 16, 32, 64), "bracket_teams": bracket_teams, "outside_teams": outside_teams,
        "has_bracket": has_bracket, "reports": reports, "reset_blockers": reset_blockers, "slots": slots, "spare_teams": spare_teams, "eligible": eligible, "confirmed": confirmed, "excluded": excluded, "rounds": rounds,
        "sections": [("Сейчас", groups["live"]), ("Готовы к старту", groups["ready"]),
                     ("Ожидают", groups["waiting"]), ("Завершены", groups["done"])],
    })


urlpatterns = [path("", index, name="console_matches"),
               path("lobby-test/", lobby_test_open, name="console_matches_lobby_test")]
