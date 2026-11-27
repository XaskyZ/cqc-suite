# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
"""Keeps the data of every MLBB lobby game of league matches (owner, 21.11.2026: collect the data after the matches)."""
from datetime import timedelta

from django.db.models import Q
from django.utils import timezone

from .models import LeagueMatch, LobbyGame, MatchEvent

WINDOW_BEFORE = timedelta(hours=12)
WINDOW_AFTER = timedelta(hours=1)
PER_TICK = 12


def _int(value):
    try:
        return max(0, min(int(value or 0), 32767))
    except (TypeError, ValueError):
        return 0


def record(match_id, lobby_id):
    if not lobby_id:
        return None
    game, _ = LobbyGame.objects.get_or_create(lobby_id=lobby_id, defaults={"match_id": match_id})
    return game


def apply(game, data):
    """Store the full getMatchUrl data and the fields the console shows."""
    if not isinstance(data, dict):
        return game
    battle = data.get("battleData") if isinstance(data.get("battleData"), dict) else {}
    game.raw = data
    game.status = str(data.get("status") or "")[:20]
    game.win_camp = _int(battle.get("win_camp"))
    game.blue_kills = _int(battle.get("blue_camp_kill"))
    game.red_kills = _int(battle.get("red_camp_kill"))
    game.save(update_fields=["raw", "status", "win_camp", "blue_kills", "red_kills", "updated_at"])
    return game


def refresh(now=None, fetch=None):
    """Called from the minute tick: register lobbies of recent matches and refresh games not finished yet."""
    from arena import mlbb_lobby
    fetch = fetch or mlbb_lobby.raw
    now = now or timezone.now()
    recent = LeagueMatch.objects.filter(scheduled_at__gte=now - WINDOW_BEFORE, scheduled_at__lte=now + WINDOW_AFTER)
    for pk, lobby_id in recent.exclude(mlbb_lobby_id="").values_list("pk", "mlbb_lobby_id"):
        record(pk, lobby_id)
    for match_id, note in MatchEvent.objects.filter(match__in=recent, action="lobby").values_list("match_id", "note"):
        if mlbb_lobby.ID_RE.match(note or ""):
            record(match_id, note)
    games = (LobbyGame.objects.filter(match__in=recent).filter(~Q(status="result") | Q(raw={}))
             .order_by("updated_at")[:PER_TICK])
    done = 0
    for game in games:
        try:
            apply(game, fetch(game.lobby_id))
            done += 1
        except Exception:  # noqa: BLE001 - one lobby must not stop the others
            continue
    return done
