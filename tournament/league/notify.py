# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
"""League notifications. Telegram goes through the site's Notification queue (delivered when
EVENT_TELEGRAM_ENABLED is on); Discord goes to the league channel webhook (LEAGUE_DISCORD_WEBHOOK_URL).
Best effort: a failed notification never breaks a match action."""
import json
import logging
import urllib.request
from datetime import timedelta

from django.conf import settings
from django.utils import timezone

logger = logging.getLogger(__name__)
PATH = "/league/my/"


def _fmt(when):
    from .services import WEEKDAYS, league_tz
    if not when:
        return "время уточняется"
    local = timezone.localtime(when, league_tz())
    return f"{WEEKDAYS[local.weekday()]} {local:%d.%m} в {local:%H:%M}"


def team_users(team, players=True):
    ids = {team.captain_id} if team.captain_id else set()
    if players:
        ids.update(team.players.exclude(user=None).values_list("user_id", flat=True))
    return ids


def lineup_users(match, team):
    from .models import LeaguePlayer
    ids = getattr(match, f"lineup_{match.side(team)}") or []
    users = set(LeaguePlayer.objects.filter(pk__in=ids).exclude(user=None).values_list("user_id", flat=True))
    return users or team_users(team)


def judges():
    from django.contrib.auth import get_user_model
    from django.db.models import Q
    from arena.roles import MATCH_MANAGER_GROUP
    from store.access import OPERATOR_GROUP
    # organizers and match managers; store-only staff (diamond desk operators) do not get match alerts
    organizers = Q(is_staff=True) & ~Q(groups__name=OPERATOR_GROUP)
    return set(get_user_model().objects.filter(Q(is_superuser=True) | Q(groups__name=MATCH_MANAGER_GROUP) | organizers,
                                               is_active=True).values_list("pk", flat=True))


def to_users(user_ids, key, title, body="", path=PATH):
    try:
        from arena.notifications import notify_users
        notify_users([u for u in user_ids if u], event_key=f"league:{key}"[:200], title=title[:180], body=body[:2000], path=path)
    except Exception:  # noqa: BLE001
        logger.warning("league notification failed", exc_info=True)


def discord(text):
    """Short timeout and a 5-minute pause after a failure, so a slow Discord never stalls match actions or the cron."""
    from django.core.cache import cache
    url = getattr(settings, "LEAGUE_DISCORD_WEBHOOK_URL", "")
    if not url or settings.DEMO_MODE or cache.get("league-discord-down"):
        return False
    try:
        req = urllib.request.Request(url, data=json.dumps({"content": text[:1900], "allowed_mentions": {"parse": []}}).encode(),
                                     headers={"Content-Type": "application/json", "User-Agent": "cqc-league"})
        urllib.request.urlopen(req, timeout=1.5).close()  # noqa: S310 - fixed https webhook from settings
        return True
    except Exception:  # noqa: BLE001
        cache.set("league-discord-down", 1, 300)
        logger.warning("league discord webhook failed", exc_info=True)
        return False


def _match(pk):
    from .models import LeagueMatch
    return LeagueMatch.objects.select_related("home", "away", "league", "reported_by").get(pk=pk)


def _score(m):
    from .models import LeagueMatch
    if m.status == LeagueMatch.Status.DOUBLE_FORFEIT:
        return "двойной техлуз (0:2 обеим)"
    if m.status == LeagueMatch.Status.FORFEIT:
        return f"{m.score_home}:{m.score_away} (техлуз)"
    return f"{m.score_home}:{m.score_away}"


def result_reported(pk):
    m = _match(pk)
    other = m.opponent(m.reported_by)
    to_users(team_users(other, players=False), f"{pk}:reported:{m.reported_at.isoformat()}",
             f"{m.reported_by} отправили результат: {m.home} {m.score_home}:{m.score_away} {m.away}",
             "Если счёт неверный, оспорьте его в кабинете капитана в течение 2 часов. Иначе он попадёт в таблицу.")


def disputed(pk):
    m = _match(pk)
    to_users(judges(), f"{pk}:disputed:{m.updated_at.isoformat()}", f"Спор по матчу {m.home} — {m.away}",
             m.dispute_reason, path="/console/league/")


def finished(pk):
    m = _match(pk)
    title = f"{m.league.get_tier_display()}, тур {m.tour}: {m.home} — {m.away}, {_score(m)}"
    for team in (m.home, m.away):
        to_users(team_users(team), f"{pk}:final:{m.status}:{m.finished_at.isoformat()}", title)
    discord(f"**{title}**")


def time_changed(pk):
    m = _match(pk)
    title = f"Матч {m.home} — {m.away} перенесён: {_fmt(m.scheduled_at)}"
    version = m.events.filter(action="time").count()  # X -> Y -> X must notify again
    for team in (m.home, m.away):
        to_users(team_users(team), f"{pk}:time:{version}", title)
    discord(title)


def reopened(pk, note):
    m = _match(pk)
    version = m.events.filter(action="reopen").count()
    title = f"Результат матча {m.home} — {m.away} отменён судьёй, матч будет сыгран заново"
    for team in (m.home, m.away):
        to_users(team_users(team), f"{pk}:reopen:{version}", title, note)


def lobby_created(pk, team_ids):
    from .models import LeagueTeam
    m = _match(pk)
    for team in LeagueTeam.objects.filter(pk__in=team_ids):
        to_users(team_users(team, players=False), f"{pk}:lobby:{m.mlbb_lobby_id}", f"Лобби MLBB для матча {m.home} — {m.away} создано",
                 "Откройте кабинет капитана с телефона и нажмите «Войти в лобби».")


def _req(pk):
    from .models import RescheduleRequest
    return RescheduleRequest.objects.select_related("match__home", "match__away", "requested_by").get(pk=pk)


def reschedule_requested(pk):
    r = _req(pk)
    other = r.match.opponent(r.requested_by)
    to_users(team_users(other, players=False), f"resched:{pk}:asked", f"{r.requested_by} просят перенести матч на {_fmt(r.proposed_at)}",
             (r.note + "\n" if r.note else "") + "Согласитесь или откажите в кабинете капитана.")


def reschedule_answered(pk):
    r = _req(pk)
    agreed = r.status == r.Status.AGREED
    to_users(team_users(r.requested_by, players=False), f"resched:{pk}:answer",
             f"Соперник {'согласен' if agreed else 'не согласен'} на перенос матча")
    if agreed:
        to_users(judges(), f"resched:{pk}:judge", f"Перенос {r.match.home} — {r.match.away} на {_fmt(r.proposed_at)}: обе команды согласны",
                 "Подтвердите в консоли.", path="/console/league/")


def reschedule_decided(pk):
    r = _req(pk)
    if r.status == r.Status.APPROVED:
        return  # time_changed-style message is sent below with the final time
    for team in (r.match.home, r.match.away):
        to_users(team_users(team, players=False), f"resched:{pk}:declined", "Судья отклонил перенос матча")


def reminders(now=None):
    """24 h / 2 h / 15 min reminders and a judge alert 30 min before a match without readiness."""
    from .models import LeagueMatch
    now = now or timezone.now()
    sent = 0
    upcoming = (LeagueMatch.objects.filter(status=LeagueMatch.Status.SCHEDULED, scheduled_at__gt=now,
                                           scheduled_at__lte=now + timedelta(hours=24))
                .select_related("home", "away", "league"))
    for m in upcoming[:200]:
        left, stamp = m.scheduled_at - now, m.scheduled_at.isoformat()
        for team in (m.home, m.away):
            opp = m.opponent(team)
            if left > timedelta(hours=2):
                to_users(team_users(team), f"{m.pk}:24h:{stamp}", f"Матч против {opp}: {_fmt(m.scheduled_at)}",
                         f"{m.league.get_tier_display()}, тур {m.tour}, BO{m.league.best_of}.")
            elif left > timedelta(minutes=15):
                if not getattr(m, f"ready_{m.side(team)}_at"):
                    to_users(team_users(team, players=False), f"{m.pk}:2h:{stamp}", f"Подтвердите готовность: матч против {opp} в {_fmt(m.scheduled_at)}",
                             "Кнопка — в кабинете капитана.")
            else:
                to_users(lineup_users(m, team), f"{m.pk}:15m:{stamp}", f"Через 15 минут матч против {opp}. Заходите в лобби.")
            sent += 1
        if left <= timedelta(minutes=30) and not (m.ready_home_at and m.ready_away_at):
            missing = ", ".join(t.name for t in (m.home, m.away) if not getattr(m, f"ready_{m.side(t)}_at"))
            to_users(judges(), f"{m.pk}:judge30:{stamp}", f"Нет готовности: {m.home} — {m.away} ({_fmt(m.scheduled_at)})",
                     f"Не подтвердили: {missing}.", path="/console/league/")
    return sent
