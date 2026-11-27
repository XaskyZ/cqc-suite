# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
"""League API for the CQC Discord bot: read-only state and changes, the bot reports a confirmed game account, and a
judge on Discord records results and technical losses from the bot panel.

Auth: `Authorization: Bearer <LEAGUE_API_TOKEN>`. No token configured = the API is closed (401).
Personal data is limited to Discord IDs and nicknames."""
import hmac
import json
import re
from datetime import timezone as dt_timezone

from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.http import JsonResponse
from django.templatetags.static import static
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST

from . import board, services
from .models import BotIdentity, League, LeagueMatch, MatchEvent
from .services import standings
from .views_public import active_season

CHANGES_LIMIT = 200
ID_RE = re.compile(r"^\d{1,24}$")


def _authorized(request):
    token = getattr(settings, "LEAGUE_API_TOKEN", "")
    header = request.headers.get("Authorization", "")
    if not token or not header.startswith("Bearer "):
        return False
    return hmac.compare_digest(header[7:].strip().encode(), token.encode())


def api(view):
    @never_cache
    @csrf_exempt
    def wrapped(request, *args, **kwargs):
        if not _authorized(request):
            return JsonResponse({"ok": False, "error": "unauthorized"}, status=401)
        return view(request, *args, **kwargs)
    return wrapped


def _iso(dt):
    return dt.astimezone(dt_timezone.utc).isoformat().replace("+00:00", "Z") if dt else None


def _url(league):
    return f"{settings.PUBLIC_BASE_URL}/league/?tier={league.tier}"


def _match(m):
    return {"id": m.pk, "tier": m.league.tier, "tour": m.tour, "home": m.home.name, "away": m.away.name,
            "scheduled_at": _iso(m.scheduled_at), "status": m.status, "score_home": m.score_home, "score_away": m.score_away,
            "url": _url(m.league), "home_ready": bool(m.ready_home_at), "away_ready": bool(m.ready_away_at),
            "lobby": bool(m.mlbb_lobby_id)}


@api
@require_GET
def state(request):
    season = active_season()
    if not season:
        return JsonResponse({"ok": True, "season": None, "leagues": []})
    leagues = []
    for league in League.objects.filter(season=season).order_by("tier"):
        rows = standings(league)
        matches = league.matches.select_related("home", "away", "league").order_by("tour", "scheduled_at", "pk")
        leagues.append({
            "tier": league.tier, "best_of": league.best_of, "url": _url(league),
            "table": [{"place": n, "team": r.team.name, "played": r.played, "wins": r.wins, "draws": r.draws,
                       "losses": r.losses, "points": r.points, "maps_for": r.maps_for, "maps_against": r.maps_against,
                       "needs_decider": r.needs_decider} for n, r in enumerate(rows, 1)],
            "teams": [{"id": r.team.pk, "name": r.team.name, "emoji": r.team.emoji,
                       "logo": f"{settings.PUBLIC_BASE_URL}{static(r.team.logo)}" if r.team.logo else None, "captain_discord_id": r.team.captain_discord_id or None,
                       "withdrawn": bool(r.team.withdrawn_at), "withdrawn_at": r.team.withdrawn_at.isoformat() if r.team.withdrawn_at else None,
                       "players": [{"nickname": p.nickname, "role": p.role, "discord_id": p.discord_id or None}
                                   for p in r.team.players.all()]} for r in rows],
            "matches": [_match(m) for m in matches],
        })
    return JsonResponse({"ok": True, "season": {"id": season.pk, "name": season.name}, "leagues": leagues})


@api
@require_GET
def changes(request):
    raw = request.GET.get("since", "")
    since = parse_datetime(raw.replace(" ", "+")) if raw else None  # "+" of a timezone arrives as a space when not escaped
    if raw and since is None:
        return JsonResponse({"ok": False, "error": "since must be an ISO datetime"}, status=400)
    if since and timezone.is_naive(since):
        since = timezone.make_aware(since, dt_timezone.utc)
    events = MatchEvent.objects.select_related("match__home", "match__away", "match__league").order_by("created_at", "pk")
    if since:
        events = events.filter(created_at__gt=since)
    events = list(events[:CHANGES_LIMIT])
    return JsonResponse({"ok": True, "now": _iso(timezone.now()), "next_since": _iso(events[-1].created_at) if events else (raw or None),
                         "more": len(events) == CHANGES_LIMIT,
                         "events": [{"id": e.pk, "at": _iso(e.created_at), "action": e.action, "match": _match(e.match)}
                                    for e in events]})


def _json_body(request):
    try:
        data = json.loads(request.body or b"{}")
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def _error_text(exc):
    if isinstance(exc, ValidationError):
        return " ".join(str(m) for m in exc.messages)
    return str(exc) or "forbidden"


def _int_field(data, key):
    value = data.get(key)
    if isinstance(value, bool):
        raise ValidationError(f"{key}: нужно целое число.")
    try:
        return int(value)
    except (TypeError, ValueError):
        raise ValidationError(f"{key}: нужно целое число.") from None


JUDGE_ACTIONS = ("forfeit", "double_forfeit", "result", "reopen")


@api
@require_POST
def judge(request):
    """A judge acts from the Discord panel. The actor is the site user who signed in with that Discord account and is
    an organizer or a match manager; everything goes through the same services as the console."""
    data = _json_body(request)
    if data is None:
        return JsonResponse({"ok": False, "error": "invalid json"}, status=400)
    from arena.models import DiscordIdentity
    actor_id = str(data.get("actor_discord_id") or "").strip()
    linked = (DiscordIdentity.objects.select_related("user").filter(discord_id=int(actor_id)).first()
              if ID_RE.match(actor_id) and len(actor_id) <= 19 else None)
    actor = linked.user if linked else None
    if actor and not services.can_manage_matches(actor) and actor_id in settings.DISCORD_JUDGE_IDS:
        from arena.roles import manager_group  # a judge named by the organizer who has not signed in since the role was granted
        actor.groups.add(manager_group())
        actor = type(actor).objects.get(pk=actor.pk)
    try:
        services.require_judge(actor)
    except PermissionDenied:
        return JsonResponse({"ok": False, "error": "Судья не найден: войдите на cqc.kz через Discord, роль судьи выдаёт организатор."},
                            status=403)
    action = data.get("action")
    if action not in JUDGE_ACTIONS:
        return JsonResponse({"ok": False, "error": "action: " + ", ".join(JUDGE_ACTIONS)}, status=400)
    reason = str(data.get("reason") or "").strip()[:500]
    try:
        match = LeagueMatch.objects.filter(pk=_int_field(data, "match_id")).first()
        if not match:
            return JsonResponse({"ok": False, "error": "match not found"}, status=404)
        if action == "forfeit":
            services.forfeit(match, actor, _int_field(data, "winner_team_id"), reason or "Техлуз (Discord)")
        elif action == "double_forfeit":
            services.double_forfeit(match, actor, reason or "Двойной техлуз (Discord)")
        elif action == "result":
            services.judge_result(match, actor, _int_field(data, "score_home"), _int_field(data, "score_away"), reason)
        else:
            services.reopen(match, actor, reason or "Отмена результата (Discord)")
    except PermissionDenied as exc:
        return JsonResponse({"ok": False, "error": _error_text(exc)}, status=403)
    except ValidationError as exc:
        return JsonResponse({"ok": False, "error": _error_text(exc)}, status=400)
    match = LeagueMatch.objects.select_related("home", "away", "league").get(pk=match.pk)
    return JsonResponse({"ok": True, "match": _match(match)})


@api
@require_POST
def identity(request):
    try:
        data = json.loads(request.body or b"{}")
    except ValueError:
        return JsonResponse({"ok": False, "error": "invalid json"}, status=400)
    if not isinstance(data, dict):
        return JsonResponse({"ok": False, "error": "invalid json"}, status=400)
    values = {k: str(data.get(k) or "").strip() for k in ("discord_id", "game_id", "server_id", "nick")}
    bad = [k for k in ("discord_id", "game_id", "server_id") if not ID_RE.match(values[k])]
    if not values["nick"] or len(values["nick"]) > 100:
        bad.append("nick")
    if bad:
        return JsonResponse({"ok": False, "error": "invalid fields", "fields": bad}, status=400)
    with transaction.atomic():
        ident, created = BotIdentity.objects.select_for_update().get_or_create(
            discord_id=values["discord_id"],
            defaults={"game_id": values["game_id"], "server_id": values["server_id"], "nickname": values["nick"]})
        if not created and (ident.game_id, ident.server_id, ident.nickname) != (values["game_id"], values["server_id"], values["nick"]):
            ident.game_id, ident.server_id, ident.nickname = values["game_id"], values["server_id"], values["nick"]
            ident.save(update_fields=["game_id", "server_id", "nickname", "updated_at"])
    applied = False
    from arena.models import DiscordIdentity
    linked = DiscordIdentity.objects.select_related("user").filter(discord_id=int(values["discord_id"])).first()
    if linked:  # already signed in with Discord before: apply right away
        from .identity import apply_bot_identity
        applied = apply_bot_identity(linked.user)
    return JsonResponse({"ok": True, "created": created, "applied": applied})


# --- roster board (league/board.py): the bot sends players and teams, takes the rosters ----------------------------

def _json_list(request, key):
    try:
        data = json.loads(request.body or b"null")
    except ValueError:
        return None
    if isinstance(data, dict):
        data = data.get(key)
    return data if isinstance(data, list) else None


@api
def board_players(request):
    """PUT (or POST) [{"discord_id", "nick", "rank", "peak", "lanes", "free_agent"}] or {"players": [...]}."""
    if request.method not in ("PUT", "POST"):
        return JsonResponse({"ok": False, "error": "use PUT"}, status=405)
    items = _json_list(request, "players")
    if items is None:
        return JsonResponse({"ok": False, "error": "body must be a JSON list of players"}, status=400)
    try:
        result = board.sync_players(items)
    except ValidationError as exc:
        return JsonResponse({"ok": False, "error": _error_text(exc)}, status=400)
    return JsonResponse({"ok": True, **result})


@api
@require_POST
def board_import(request):
    """[{"key", "name", "emoji", "captainId", "slots": {lane: discord_id}, "subs": [discord_id]}] or {"teams": [...]}."""
    items = _json_list(request, "teams")
    if items is None:
        return JsonResponse({"ok": False, "error": "body must be a JSON list of teams"}, status=400)
    try:
        result = board.import_teams(items)
    except ValidationError as exc:
        return JsonResponse({"ok": False, "error": _error_text(exc)}, status=400)
    return JsonResponse({"ok": True, **result})


@api
@require_GET
def board_roster(request):
    """Rosters of the board. ?since=<iso updated_at from the previous answer> → {"changed": false} when nothing moved."""
    updated = board.version()
    raw = request.GET.get("since", "")
    if raw:
        since = parse_datetime(raw.replace(" ", "+"))
        if since is None:
            return JsonResponse({"ok": False, "error": "since must be an ISO datetime"}, status=400)
        if timezone.is_naive(since):
            since = timezone.make_aware(since, dt_timezone.utc)
        if updated is None or updated <= since:
            return JsonResponse({"ok": True, "changed": False, "updated_at": updated.isoformat() if updated else None})
    return JsonResponse({"ok": True, "changed": True, "updated_at": updated.isoformat() if updated else None, "teams": board.roster()})


@api
def board_team_roster(request, key):
    """PUT {"captain_discord_id", "slots": {lane: discord_id or null}, "subs": [discord_id]}: the whole roster of one team
    as set in Discord (last write wins). Answer: the team in the shape of GET /league/api/roster/."""
    if request.method != "PUT":
        return JsonResponse({"ok": False, "error": "use PUT"}, status=405)
    data = _json_body(request)
    if data is None:
        return JsonResponse({"ok": False, "error": "body must be a JSON object"}, status=400)
    try:
        team = board.set_roster(key, data)
    except ValidationError as exc:
        return JsonResponse({"ok": False, "error": _error_text(exc)}, status=400 if "нет на доске" not in _error_text(exc) else 404)
    return JsonResponse({"ok": True, "team": team, "updated_at": board.version().isoformat()})
