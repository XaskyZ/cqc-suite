# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
"""Season lifecycle: deciding maps for unbreakable ties, closing a season (final tables, champions) and starting the
next one with teams moved between leagues S/A/B by the organizers' decision."""
from django.contrib.admin.models import ADDITION, CHANGE, LogEntry
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from .models import DecidingMap, League, LeaguePlayer, LeagueTeam, Season
from .services import require_judge, standings

TIERS = ("S", "A", "B")
OUT = "out"
# where the zones point; the organizers decide every move themselves (admins, 19.11.2026: case by case)
HINTS = {("A", "up"): "кандидат в лигу S", ("A", "playoff"): "стыковой матч с лигой B", ("B", "playoff"): "стыковой матч за лигу A"}


def _require_organizer(actor):
    if not (actor and actor.is_authenticated and actor.is_active and actor.is_staff):
        raise PermissionDenied("Сезон завершает и открывает только организатор.")


def _log(actor, obj, flag, text):
    LogEntry.objects.create(user_id=actor.pk, content_type_id=ContentType.objects.get_for_model(type(obj)).pk,
                            object_id=str(obj.pk), object_repr=str(obj)[:200], action_flag=flag, change_message=text[:2000])


def state(season):
    """What blocks closing the season: unplayed matches and ties waiting for a deciding map."""
    unplayed, ties = 0, {}
    for league in season.leagues.all():
        unplayed += sum(1 for m in league.matches.all() if not m.is_finished)
        flagged = [r.team for r in standings(league) if r.needs_decider]
        if flagged:
            ties[league.tier] = flagged
    has_matches = any(league.matches.exists() for league in season.leagues.all())
    return {"unplayed": unplayed, "ties": ties, "can_close": has_matches and not unplayed and not ties and not season.closed_at}


@transaction.atomic
def record_decider(league, actor, winner_id, loser_id, note=""):
    require_judge(actor)
    league = League.objects.select_for_update().select_related("season").get(pk=league.pk)
    if league.season.closed_at:
        raise ValidationError("Сезон уже завершён.")
    # teams level before any deciding map (a team that already won one may still need another)
    level = {r.team.pk for r in standings(league, use_deciders=False) if r.needs_decider}
    if winner_id == loser_id or winner_id not in level or loser_id not in level:
        raise ValidationError("Решающая карта — только между командами, которым она нужна по таблице.")
    return DecidingMap.objects.create(league=league, winner_id=winner_id, loser_id=loser_id, note=(note or "").strip()[:300],
                                      created_by=actor)


@transaction.atomic
def close_season(season, actor):
    _require_organizer(actor)
    season = Season.objects.select_for_update().get(pk=season.pk)
    info = state(season)
    if not info["can_close"]:
        if season.closed_at:
            raise ValidationError("Сезон уже завершён.")
        if info["unplayed"]:
            raise ValidationError(f"Не все матчи сыграны: осталось {info['unplayed']}.")
        if info["ties"]:
            raise ValidationError("Сначала сыграйте решающие карты: " + "; ".join(
                f"лига {tier}: " + ", ".join(t.name for t in teams) for tier, teams in info["ties"].items()))
        raise ValidationError("В сезоне нет матчей.")
    for league in season.leagues.select_for_update():
        rows = standings(league)
        league.final_table = [{"place": n, "team_id": r.team.pk, "team": r.team.name, "played": r.played, "wins": r.wins,
                               "draws": r.draws, "losses": r.losses, "maps_for": r.maps_for, "maps_against": r.maps_against,
                               "points": r.points} for n, r in enumerate(rows, 1)]
        league.champion = rows[0].team if rows else None
        league.save(update_fields=["final_table", "champion"])
    season.is_active, season.closed_at = False, timezone.now()
    season.save(update_fields=["is_active", "closed_at"])
    champions = ", ".join(f"{l.get_tier_display()}: {l.champion}" for l in season.leagues.all() if l.champion_id)
    _log(actor, season, CHANGE, f"Сезон завершён. Чемпионы — {champions or 'нет'}")
    return season


@transaction.atomic
def set_stream(season, actor, url):
    """Broadcast link of the season shown on the home and league pages; empty removes the banner."""
    from urllib.parse import urlsplit
    _require_organizer(actor)
    url = (url or "").strip()
    if url:
        parts = urlsplit(url)
        if parts.scheme != "https" or not parts.hostname or "." not in parts.hostname or parts.username or parts.password or len(url) > 300:
            raise ValidationError("Укажите ссылку на трансляцию, начинающуюся с https://")
    season = Season.objects.select_for_update().get(pk=season.pk)
    season.stream_url = url
    season.save(update_fields=["stream_url"])
    _log(actor, season, CHANGE, f"Трансляция: {url or 'убрана'}")
    return season


def suggestions(season):
    """Each team of a closed season with its final place and the zone hint, for the move form."""
    items = []
    for league in season.leagues.order_by("tier"):
        total = len(league.final_table)
        for row in league.final_table:
            zone = ""
            if league.tier == "A" and row["place"] <= 2:
                zone = "up"
            elif league.tier == "A" and row["place"] == total and total > 3:
                zone = "playoff"
            elif league.tier == "B" and row["place"] == 1:
                zone = "playoff"
            items.append({"team_id": row["team_id"], "team": row["team"], "tier": league.tier, "place": row["place"],
                          "hint": HINTS.get((league.tier, zone), "")})
    return items


@transaction.atomic
def start_season(previous, actor, name, moves):
    """New active season: leagues S/A/B with the previous settings, teams copied with their players into the tier the
    organizer chose (moves: team_id -> "S"/"A"/"B"/"out"; teams not listed keep their tier)."""
    _require_organizer(actor)
    previous = Season.objects.select_for_update().get(pk=previous.pk)
    if not previous.closed_at:
        raise ValidationError("Сначала завершите текущий сезон.")
    if Season.objects.filter(is_active=True).exists():
        raise ValidationError("Активный сезон уже есть.")
    name = (name or "").strip()[:100]
    if not name:
        raise ValidationError("Укажите название сезона.")
    for value in moves.values():
        if value not in TIERS + (OUT,):
            raise ValidationError("Неизвестная лига.")
    season = Season.objects.create(name=name, is_active=True)
    old = {l.tier: l for l in previous.leagues.all()}
    leagues = {}
    for tier in TIERS:
        src = old.get(tier)
        leagues[tier] = League.objects.create(season=season, tier=tier, best_of=getattr(src, "best_of", 2), legs=getattr(src, "legs", 2),
                                              overdue_hours=getattr(src, "overdue_hours", 1), forfeit_hours=getattr(src, "forfeit_hours", 23))
    moved = []
    for team in LeagueTeam.objects.filter(league__season=previous).select_related("league").prefetch_related("players"):
        target = moves.get(team.pk, team.league.tier)
        if target == OUT:
            moved.append(f"{team.name}: выбывает")
            continue
        copy = LeagueTeam.objects.create(league=leagues[target], name=team.name, emoji=team.emoji, logo=team.logo,
                                         captain=team.captain, captain_discord_id=team.captain_discord_id, captain_name=team.captain_name)
        LeaguePlayer.objects.bulk_create([LeaguePlayer(team=copy, nickname=p.nickname, role=p.role, discord_id=p.discord_id,
                                                       user=p.user, stars=p.stars, order=p.order) for p in team.players.all()])
        if target != team.league.tier:
            moved.append(f"{team.name}: {team.league.tier} → {target}")
    _log(actor, season, ADDITION, f"Новый сезон после «{previous.name}». Переходы: {'; '.join(moved) or 'нет'}")
    return season
