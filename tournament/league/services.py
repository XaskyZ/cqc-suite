"""League rules. Every state change runs in a transaction with the match row locked."""
import re
from dataclasses import dataclass, field
from datetime import datetime, time as dtime, timedelta
from zoneinfo import ZoneInfo

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from arena.roles import can_manage_matches

from . import notify
from .models import League, LeagueMatch, LeaguePlayer, LeagueTeam, MatchEvent, RescheduleRequest

S = LeagueMatch.Status
DISPUTE_WINDOW = timedelta(hours=2)
REPORT_EARLY = timedelta(minutes=10)
READY_OPENS = timedelta(hours=4)  # readiness can be confirmed from 4 h before the match (admins, 19.11.2026)
WEEKDAYS = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]



_TEST_NAME = re.compile(r"(?:(?:^|\s)Т|тест\s*)(\d+)\s*$", re.IGNORECASE)


def test_number(name):
    """Номер тестовой команды («CCG Т3», «Revise Тест 5» → 3, 5) или None для настоящей."""
    m = _TEST_NAME.search(name or "")
    return int(m.group(1)) if m else None


def team_order(name):
    """Порядок в списках: настоящие команды по имени, затем тестовые по номеру."""
    n = test_number(name)
    return (n is not None, n or 0, (name or "").lower())

def league_tz():
    from arena.models import Tournament
    name = Tournament.objects.order_by("pk").values_list("timezone_name", flat=True).first() or "Asia/Almaty"
    try:
        return ZoneInfo(name)
    except Exception:  # noqa: BLE001
        return ZoneInfo("Asia/Almaty")


# ---------- schedule ----------

def round_robin(team_ids, legs=1):
    """Circle method. Returns tours as lists of (home, away) pairs; with an odd count one team rests each tour."""
    ids = list(team_ids)
    if len(ids) < 2:
        return []
    if len(ids) % 2:
        ids.append(None)
    n = len(ids)
    tours, homes = [], {}
    for r in range(n - 1):
        pairs = []
        for i in range(n // 2):
            a, b = ids[i], ids[n - 1 - i]
            if a is None or b is None:
                continue
            # balance home games inside a leg: the team with fewer home games so far hosts
            if homes.get(b, 0) < homes.get(a, 0) or (homes.get(b, 0) == homes.get(a, 0) and r % 2):
                a, b = b, a
            homes[a] = homes.get(a, 0) + 1
            pairs.append((a, b))
        tours.append(pairs)
        ids.insert(1, ids.pop())
    if legs >= 2:
        tours += [[(b, a) for a, b in pairs] for pairs in tours]
    return tours


def game_days(first_day, weekdays, count):
    days, d = [], first_day
    weekdays = sorted(set(weekdays)) or [first_day.weekday()]
    while len(days) < count:
        if d.weekday() in weekdays:
            days.append(d)
        d += timedelta(days=1)
    return days


@transaction.atomic
def generate_schedule(league, actor, *, first_day=None, weekdays=(), at=dtime(20, 0)):
    require_judge(actor)
    league = League.objects.select_for_update().get(pk=league.pk)
    if league.matches.exclude(status=S.SCHEDULED).exists():
        raise ValidationError("В лиге уже есть сыгранные или отправленные матчи — расписание не пересоздаётся.")
    if MatchEvent.objects.filter(match__league=league).exists() or RescheduleRequest.objects.filter(match__league=league).exists():
        raise ValidationError("Капитаны уже работают с матчами (готовность, составы, переносы) — расписание не пересоздаётся. "
                              "Меняйте время отдельных матчей.")
    team_ids = list(league.teams.order_by("pk").values_list("pk", flat=True))
    tours = round_robin(team_ids, league.legs)
    if not tours:
        raise ValidationError("Для расписания нужно минимум 2 команды.")
    league.matches.all().delete()
    tz = league_tz()
    dates = game_days(first_day, weekdays, len(tours)) if first_day else [None] * len(tours)
    created = []
    for number, (pairs, day) in enumerate(zip(tours, dates), start=1):
        when = datetime.combine(day, at, tzinfo=tz) if day else None
        for home, away in pairs:
            created.append(LeagueMatch(league=league, tour=number, home_id=home, away_id=away, scheduled_at=when))
    LeagueMatch.objects.bulk_create(created)
    return len(created)


def tour_rest(league, tour):
    playing = set()
    for m in league.matches.filter(tour=tour):
        playing.update((m.home_id, m.away_id))
    return [t for t in league.teams.all() if t.pk not in playing]


# ---------- standings ----------

@dataclass
class Row:
    team: LeagueTeam
    played: int = 0
    wins: int = 0
    draws: int = 0
    losses: int = 0
    maps_for: int = 0
    maps_against: int = 0
    form: list = field(default_factory=list)
    needs_decider: bool = False  # level on points, map difference and head-to-head: a deciding map is needed

    @property
    def points(self):
        return self.maps_for

    @property
    def diff(self):
        return self.maps_for - self.maps_against


def match_maps(m):
    """(home maps, away maps) as they count in the table."""
    if m.status == S.DOUBLE_FORFEIT:
        return 0, 0
    return m.score_home or 0, m.score_away or 0


def _apply(row, mine, theirs, double=False):
    row.played += 1
    row.maps_for += mine
    row.maps_against += 2 if double else theirs
    if double or mine < theirs:
        row.losses += 1
        row.form.append("l")
    elif mine > theirs:
        row.wins += 1
        row.form.append("w")
    else:
        row.draws += 1
        row.form.append("d")


def standings(league, use_deciders=True):
    teams = list(league.teams.prefetch_related("players"))
    rows = {t.pk: Row(team=t) for t in teams}
    deciders = list(league.deciders.values_list("winner_id", "loser_id")) if league.pk and use_deciders else []
    finished = [m for m in league.matches.order_by("tour", "pk") if m.is_finished]
    for m in finished:
        h, a = match_maps(m)
        double = m.status == S.DOUBLE_FORFEIT
        if m.home_id in rows:
            _apply(rows[m.home_id], h, a, double)
        if m.away_id in rows:
            _apply(rows[m.away_id], a, h, double)

    def head_to_head(ids):
        pts = dict.fromkeys(ids, 0)
        for m in finished:
            if m.home_id in pts and m.away_id in pts:
                h, a = match_maps(m)
                pts[m.home_id] += h
                pts[m.away_id] += a
        return pts

    def split(group, key):
        """Consecutive runs of rows with equal key (group is already sorted by it)."""
        runs, i = [], 0
        while i < len(group):
            j = i
            while j < len(group) and key(group[j]) == key(group[i]):
                j += 1
            runs.append(group[i:j])
            i = j
        return runs

    def rank_tied(group):
        """Head-to-head among the tied teams, repeated for teams that are still level; a tie that head-to-head
        cannot break is marked for a deciding map (judge decides), order then is by name."""
        if len(group) == 1:
            return group
        h2h = head_to_head([r.team.pk for r in group])
        group = sorted(group, key=lambda r: -h2h[r.team.pk])
        runs = split(group, lambda r: h2h[r.team.pk])
        if len(runs) == 1:
            # deciding maps recorded by the judge order the teams; whoever is still level needs one
            won = {r.team.pk: 0 for r in group}
            for winner, loser in deciders:
                if winner in won and loser in won:
                    won[winner] += 1
            group = sorted(group, key=lambda r: (-won[r.team.pk], r.team.name.lower()))
            full = (len(teams) - 1) * league.legs
            if all(r.played >= full for r in group):  # only matters once the season is over
                for run in split(group, lambda r: won[r.team.pk]):
                    if len(run) > 1:
                        for r in run:
                            r.needs_decider = True
            return group
        return [row for run in runs for row in rank_tied(run)]

    ordered = sorted(rows.values(), key=lambda r: (-r.points, -r.diff))
    result = []
    for group in split(ordered, lambda r: (r.points, r.diff)):
        result.extend(rank_tied(group))
    # при равных очках и разнице: настоящие команды выше тестовых, тестовые по номеру (sort устойчивый)
    result.sort(key=lambda r: (-r.points, -r.diff, test_number(r.team.name) is not None, test_number(r.team.name) or 0))
    for r in result:
        r.form = r.form[-5:]
    return result


# ---------- permissions ----------

def require_judge(actor):
    if not can_manage_matches(actor):
        raise PermissionDenied("Действие доступно только судье или организатору.")


def team_of_captain(user, match):
    if not (user and user.is_authenticated):
        return None
    for team in (match.home, match.away):
        if team.captain_id == user.pk:
            return team
    return None


def _require_captain(user, match):
    team = team_of_captain(user, match)
    if not team:
        raise PermissionDenied("Это может сделать только капитан команды из этого матча.")
    if match.home.captain_id == match.away.captain_id:
        raise PermissionDenied("Один человек записан капитаном обеих команд. Обратитесь к организатору.")
    if not match.league.season.is_active:
        raise ValidationError("Сезон закрыт.")
    return team


def _lock(match):
    # lock only the match row: locking the joined team rows would serialise every action of a league on PostgreSQL
    locked = (LeagueMatch.objects.select_for_update(of=("self",))
              .select_related("home", "away", "league", "league__season").get(pk=match.pk))
    if locked.league.season.closed_at:
        raise ValidationError("Сезон завершён, результаты больше не меняются.")
    return locked


def _close_requests(match, actor, note):
    """Open reschedule requests lose their meaning once the match is played or its time is set by a judge."""
    open_ = match.reschedules.filter(status__in=[RescheduleRequest.Status.PENDING, RescheduleRequest.Status.AGREED])
    if open_.update(status=RescheduleRequest.Status.DECLINED, decided_by=actor if getattr(actor, "pk", None) else None):
        _event(match, actor, "reschedule_closed", note)


def _event(match, actor, action, note=""):
    MatchEvent.objects.create(match=match, actor=actor if getattr(actor, "pk", None) else None, action=action, note=note[:2000])


def _reason(text):
    text = (text or "").strip()
    if not text:
        raise ValidationError("Укажите причину.")
    return text[:1000]


def _later(fn, *args):
    # robust: a failing notification after commit must not turn a finished action into a 500
    transaction.on_commit(lambda: fn(*args), robust=True)


# ---------- captain actions ----------

def ready_opens_at(match):
    return match.scheduled_at - READY_OPENS if match.scheduled_at else None


@transaction.atomic
def set_ready(match, user, now=None):
    now = now or timezone.now()
    match = _lock(match)
    team = _require_captain(user, match)
    if match.status != S.SCHEDULED:
        raise ValidationError("Матч уже сыгран или ждёт решения.")
    opens = ready_opens_at(match)
    if opens and now < opens:
        local = timezone.localtime(opens, league_tz())
        raise ValidationError(f"Готовность открывается за 4 часа до матча: с {local:%d.%m %H:%M}.")
    field_name = f"ready_{match.side(team)}_at"
    if not getattr(match, field_name):
        setattr(match, field_name, timezone.now())
        match.save(update_fields=[field_name, "updated_at"])
        _event(match, user, "ready", team.name)
    return match


@transaction.atomic
def set_lineup(match, user, player_ids):
    match = _lock(match)
    team = _require_captain(user, match)
    if match.is_finished:
        raise ValidationError("Матч уже сыгран.")
    ids = sorted({int(p) for p in player_ids})
    if len(ids) != 5:
        raise ValidationError("В составе на матч должно быть ровно 5 игроков.")
    if LeaguePlayer.objects.filter(team=team, pk__in=ids).count() != 5:
        raise ValidationError("В составе могут быть только игроки вашей команды.")
    field_name = f"lineup_{match.side(team)}"
    setattr(match, field_name, ids)
    match.save(update_fields=[field_name, "updated_at"])
    _event(match, user, "lineup", team.name)
    return match


@transaction.atomic
def _evidence(url):
    from django.core.validators import URLValidator
    url = (url or "").strip()
    if not url:
        raise ValidationError("Приложите ссылку на скриншот результата.")
    if len(url) > 1000:
        raise ValidationError("Ссылка слишком длинная.")
    try:
        URLValidator(schemes=["http", "https"])(url)
    except ValidationError:
        raise ValidationError("Ссылка на скриншот должна начинаться с https://.") from None
    return url


@transaction.atomic
def report(match, user, outcome, evidence_url="", now=None):
    """outcome: "win" (the reporting team won 2:0) or "draw" (1:1). Losers do not report.
    The reporting team must have confirmed readiness and picked its 5 players, and attaches a screenshot link."""
    now = now or timezone.now()
    match = _lock(match)
    team = _require_captain(user, match)
    if match.status != S.SCHEDULED:
        raise ValidationError("Результат уже отправлен или матч закрыт.")
    if match.scheduled_at and now < match.scheduled_at - REPORT_EARLY:
        raise ValidationError("Матч ещё не начался.")
    side = match.side(team)
    if not getattr(match, f"ready_{side}_at") or len(getattr(match, f"lineup_{side}") or []) != 5:
        raise ValidationError("Сначала подтвердите готовность и выберите состав на матч (5 игроков).")
    match.evidence_url = _evidence(evidence_url)
    if outcome == "win":
        mine, theirs = 2, 0
    elif outcome == "draw":
        mine, theirs = 1, 1
    else:
        raise ValidationError("Выберите результат: победа 2:0 или ничья 1:1.")
    if match.side(team) == "home":
        match.score_home, match.score_away = mine, theirs
    else:
        match.score_home, match.score_away = theirs, mine
    match.status, match.reported_by, match.reported_at, match.dispute_reason = S.REPORTED, team, now, ""
    match.save()
    _event(match, user, "report", f"{team.name}: {match.score_home}:{match.score_away}")
    _close_requests(match, user, "Матч сыгран")
    _later(notify.result_reported, match.pk)
    return match


@transaction.atomic
def accept_report(match, user):
    match = _lock(match)
    team = _require_captain(user, match)
    if match.status != S.REPORTED or team.pk == match.reported_by_id:
        raise ValidationError("Подтвердить может только соперник отправившей команды.")
    _finish(match, S.CONFIRMED, user, "accept", team.name)
    return match


@transaction.atomic
def dispute(match, user, reason, now=None):
    now = now or timezone.now()
    match = _lock(match)
    team = _require_captain(user, match)
    if match.status != S.REPORTED or team.pk == match.reported_by_id:
        raise ValidationError("Оспорить можно только результат, отправленный соперником.")
    if match.reported_at and now > match.reported_at + DISPUTE_WINDOW:
        raise ValidationError("Время на спор (2 часа) вышло. Обратитесь к судье.")
    match.status, match.dispute_reason = S.DISPUTED, _reason(reason)
    match.save(update_fields=["status", "dispute_reason", "updated_at"])
    _event(match, user, "dispute", match.dispute_reason)
    _later(notify.disputed, match.pk)
    return match


def _finish(match, status, actor, action, note=""):
    match.status, match.finished_at = status, timezone.now()
    match.save()
    _event(match, actor, action, note)
    _close_requests(match, actor, "Матч закрыт")
    _later(notify.finished, match.pk)


def _unchanged(match, status, home, away):
    """A repeated judge submit with the same outcome must not re-send the result to everyone."""
    return match.status == status and (match.score_home, match.score_away) == (home, away)


def auto_confirm(now=None):
    """Reports not disputed within the window become final."""
    now = now or timezone.now()
    done = 0
    for pk in LeagueMatch.objects.filter(status=S.REPORTED, reported_at__lte=now - DISPUTE_WINDOW).values_list("pk", flat=True)[:20]:
        with transaction.atomic():
            match = _lock(LeagueMatch(pk=pk))
            if match.status == S.REPORTED and match.reported_at <= now - DISPUTE_WINDOW:
                _finish(match, S.CONFIRMED, None, "auto_confirm", "Соперник не оспорил за 2 часа")
                done += 1
    return done


def overdue_at(match):
    return match.scheduled_at + timedelta(hours=match.league.overdue_hours) if match.scheduled_at else None


def auto_forfeit_at(match):
    due = overdue_at(match)
    return due + timedelta(hours=match.league.forfeit_hours) if due else None


def auto_forfeit(now=None):
    """Matches nobody reported long after the start: technical loss to the side without readiness, double when
    neither confirmed. When both confirmed readiness the match stays in the judge queue."""
    now = now or timezone.now()
    done = 0
    candidates = (LeagueMatch.objects.filter(status=S.SCHEDULED, scheduled_at__lte=now, league__season__is_active=True)
                  .exclude(ready_home_at__isnull=False, ready_away_at__isnull=False).select_related("league"))
    for m in candidates.order_by("scheduled_at")[:50]:
        if done >= 20 or auto_forfeit_at(m) > now:
            continue
        with transaction.atomic():
            match = _lock(m)
            if match.status != S.SCHEDULED or auto_forfeit_at(match) > now or (match.ready_home_at and match.ready_away_at):
                continue
            if not match.ready_home_at and not match.ready_away_at:
                match.score_home = match.score_away = 0
                match.forfeit_reason = "Автоматически: результата нет, обе команды не подтвердили готовность."
                _finish(match, S.DOUBLE_FORFEIT, None, "auto_double_forfeit", match.forfeit_reason)
            else:
                loser = match.away if match.ready_home_at else match.home
                match.score_home, match.score_away = (2, 0) if match.ready_home_at else (0, 2)
                match.forfeit_reason = f"Автоматически: результата нет, {loser.name} не подтвердили готовность."
                _finish(match, S.FORFEIT, None, "auto_forfeit", match.forfeit_reason)
            done += 1
    return done


# ---------- MLBB lobby ----------

def create_lobby(match, user):
    """A captain of the match (or a judge) opens a lobby in the MLBB Tournament Tool; an unplayed one is reused.
    Returns True when a new lobby was made. The row is locked so that two clicks make one lobby."""
    from arena import mlbb_lobby
    match = LeagueMatch.objects.select_related("home", "away", "league__season").get(pk=match.pk)
    team = None if can_manage_matches(user) else _require_captain(user, match)
    if match.status != S.SCHEDULED:
        raise ValidationError("Матч уже сыгран или ждёт решения.")
    seen = match.mlbb_lobby_id
    with transaction.atomic():  # a double click must not make two lobbies: the second request waits and sees the first
        fresh = LeagueMatch.objects.select_for_update().get(pk=match.pk).mlbb_lobby_id
        if fresh != seen or mlbb_lobby.reusable(fresh):
            return False
        lobby_id = mlbb_lobby.create(f"CQC {match.league.tier}{match.tour} {match.home.name} vs {match.away.name}")
        from .lobby_games import record
        record(match.pk, match.mlbb_lobby_id)  # the previous game's lobby stays on record
        record(match.pk, lobby_id)
        LeagueMatch.objects.filter(pk=match.pk).update(mlbb_lobby_id=lobby_id)
    _event(match, user, "lobby", lobby_id)
    others = [t for t in (match.home, match.away) if t != team]
    _later(notify.lobby_created, match.pk, [t.pk for t in others])
    return True


def lobby_link(match, user):
    """Current join link of the match lobby for its captains and judges."""
    from arena import mlbb_lobby
    if not can_manage_matches(user):
        _require_captain(user, match)
    state = mlbb_lobby.current(match.mlbb_lobby_id)
    if not state["open"] or not state["url"] or state["status"] in ("battle", "result"):
        raise ValidationError("Это лобби уже закрыто: " + mlbb_lobby.STATUS_TEXT.get(state["status"], "оно недоступно")
                              + ". Для следующей игры создайте новое.")
    return state["url"]


# ---------- reschedule ----------

@transaction.atomic
def request_reschedule(match, user, proposed_at, note=""):
    match = _lock(match)
    team = _require_captain(user, match)
    if match.status != S.SCHEDULED:
        raise ValidationError("Перенести можно только несыгранный матч.")
    if not proposed_at or proposed_at <= timezone.now():
        raise ValidationError("Укажите новое время в будущем.")
    if match.reschedules.filter(status__in=[RescheduleRequest.Status.PENDING, RescheduleRequest.Status.AGREED]).exists():
        raise ValidationError("По этому матчу уже есть запрос на перенос.")
    req = RescheduleRequest.objects.create(match=match, requested_by=team, proposed_at=proposed_at, note=(note or "").strip()[:300])
    _event(match, user, "reschedule_request", f"{team.name}: {timezone.localtime(proposed_at, league_tz()):%d.%m %H:%M}")
    _later(notify.reschedule_requested, req.pk)
    return req


@transaction.atomic
def answer_reschedule(req, user, agree):
    req = RescheduleRequest.objects.select_for_update().get(pk=req.pk)
    match = _lock(req.match)
    team = _require_captain(user, match)
    if req.status != RescheduleRequest.Status.PENDING or team.pk == req.requested_by_id:
        raise ValidationError("Ответить может только соперник, пока запрос ждёт ответа.")
    if agree and (match.status != S.SCHEDULED or req.proposed_at <= timezone.now()):
        raise ValidationError("Матч уже сыгран или предложенное время прошло. Попросите новый перенос.")
    req.status = RescheduleRequest.Status.AGREED if agree else RescheduleRequest.Status.DECLINED
    req.declined_by_opponent = not agree
    req.save(update_fields=["status", "declined_by_opponent", "updated_at"])
    _event(match, user, "reschedule_agree" if agree else "reschedule_decline", team.name)
    _later(notify.reschedule_answered, req.pk)
    return req


def opponent_has_no_captain(req):
    """True when the team that must answer a reschedule request has no captain (the judge may then approve directly)."""
    return req.match.opponent(req.requested_by).captain_id is None


def tz_caption():
    """«Время по Алматы (UTC+5)»: league zone name and current UTC offset, not hardcoded."""
    tz = league_tz()
    off = timezone.localtime(timezone.now(), tz).utcoffset()
    minutes = int(off.total_seconds() // 60)
    sign = "+" if minutes >= 0 else "-"
    h, m = divmod(abs(minutes), 60)
    city = tz.key.split("/")[-1].replace("_", " ")
    city = {"Almaty": "Алматы", "Astana": "Астане", "Moscow": "Москве", "Kyiv": "Киеву"}.get(city, city)
    return f"Время по {city} (UTC{sign}{h}{f':{m:02d}' if m else ''})"


@transaction.atomic
def decide_reschedule(req, actor, approve, when=None):
    require_judge(actor)
    req = RescheduleRequest.objects.select_for_update().get(pk=req.pk)
    if req.status not in (RescheduleRequest.Status.PENDING, RescheduleRequest.Status.AGREED):
        raise ValidationError("Запрос уже закрыт.")
    match = _lock(req.match)
    no_opp_captain = req.status == RescheduleRequest.Status.PENDING and opponent_has_no_captain(req)
    if approve:
        if req.status != RescheduleRequest.Status.AGREED and not no_opp_captain:
            raise ValidationError("Соперник ещё не согласился на перенос. Утвердить можно после его согласия.")
        if match.status != S.SCHEDULED:
            raise ValidationError("Матч уже сыгран — переносить нечего.")
        if (when or req.proposed_at) <= timezone.now():
            raise ValidationError("Предложенное время уже прошло. Укажите новое время.")
    req.status = RescheduleRequest.Status.APPROVED if approve else RescheduleRequest.Status.DECLINED
    req.decided_by = actor
    req.save(update_fields=["status", "decided_by", "updated_at"])
    if approve:
        if no_opp_captain:
            _event(match, actor, "reschedule_judge", "утверждено судьёй: у соперника нет капитана")
        _set_time(match, actor, when or req.proposed_at)
        _later(notify.time_changed, match.pk)
    else:
        _event(match, actor, "reschedule_declined", "")
    _later(notify.reschedule_decided, req.pk)
    return req


# ---------- judge actions ----------

def _set_time(match, actor, when):
    match.scheduled_at = when
    match.ready_home_at = match.ready_away_at = None
    match.save(update_fields=["scheduled_at", "ready_home_at", "ready_away_at", "updated_at"])
    _event(match, actor, "time", f"{timezone.localtime(when, league_tz()):%d.%m %H:%M}" if when else "без времени")


@transaction.atomic
def set_time(match, actor, when):
    require_judge(actor)
    match = _lock(match)
    if match.status != S.SCHEDULED:
        raise ValidationError("Время меняется только у несыгранного матча.")
    _set_time(match, actor, when)
    _close_requests(match, actor, "Судья назначил время")
    _later(notify.time_changed, match.pk)
    return match


VALID_SCORES = {(2, 0), (1, 1), (0, 2)}


@transaction.atomic
def judge_result(match, actor, score_home, score_away, note=""):
    require_judge(actor)
    match = _lock(match)
    if (score_home, score_away) not in VALID_SCORES:
        raise ValidationError("Счёт BO2: 2:0, 1:1 или 0:2.")
    if _unchanged(match, S.CONFIRMED, score_home, score_away):
        return match
    match.score_home, match.score_away = score_home, score_away
    match.forfeit_reason = ""
    _finish(match, S.CONFIRMED, actor, "judge_result", f"{score_home}:{score_away} {note}".strip())
    return match


@transaction.atomic
def forfeit(match, actor, winner_id, reason):
    require_judge(actor)
    match = _lock(match)
    if winner_id not in (match.home_id, match.away_id):
        raise ValidationError("Победителем должна быть одна из команд матча.")
    score = (2, 0) if winner_id == match.home_id else (0, 2)
    if _unchanged(match, S.FORFEIT, *score):
        return match
    match.score_home, match.score_away = score
    match.forfeit_reason = _reason(reason)
    _finish(match, S.FORFEIT, actor, "forfeit", match.forfeit_reason)
    return match


@transaction.atomic
def double_forfeit(match, actor, reason):
    require_judge(actor)
    match = _lock(match)
    if _unchanged(match, S.DOUBLE_FORFEIT, 0, 0):
        return match
    match.score_home = match.score_away = 0
    match.forfeit_reason = _reason(reason)
    _finish(match, S.DOUBLE_FORFEIT, actor, "double_forfeit", match.forfeit_reason)
    return match


@transaction.atomic
def review_declined(req, actor, forfeit_requester, reason=""):
    """The opponent refused a reschedule: the judge gives the requesting team a technical loss or keeps the match."""
    require_judge(actor)
    req = RescheduleRequest.objects.select_for_update().select_related("requested_by").get(pk=req.pk)
    if not req.declined_by_opponent or req.judge_reviewed_at:
        raise ValidationError("Этот отказ уже рассмотрен.")
    req.judge_reviewed_at, req.decided_by = timezone.now(), actor
    req.save(update_fields=["judge_reviewed_at", "decided_by", "updated_at"])
    match = req.match
    if forfeit_requester:
        if match.status != S.SCHEDULED:
            raise ValidationError("Матч уже сыгран или закрыт.")
        winner = match.away_id if req.requested_by_id == match.home_id else match.home_id
        forfeit(match, actor, winner, reason or f"Соперник отказал в переносе, {req.requested_by.name} не играют в назначенное время.")
    else:
        _event(match, actor, "reschedule_decline_kept", "Отказ в переносе рассмотрен, матч по расписанию")
    return req


@transaction.atomic
def reopen(match, actor, reason):
    require_judge(actor)
    match = _lock(match)
    if match.status == S.SCHEDULED:
        raise ValidationError("Матч и так ожидается.")
    note = _reason(reason)
    match.status = S.SCHEDULED
    match.score_home = match.score_away = None
    match.reported_by, match.reported_at, match.finished_at = None, None, None
    match.dispute_reason = match.forfeit_reason = ""
    match.ready_home_at = match.ready_away_at = None
    match.lineup_home, match.lineup_away = [], []
    match.save()
    _event(match, actor, "reopen", note)
    _later(notify.reopened, match.pk, note)
    return match
