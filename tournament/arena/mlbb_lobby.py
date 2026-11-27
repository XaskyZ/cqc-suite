# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
"""In-game lobby through the official MLBB Tournament Tool (play.mobilelegends.com/match/).

The tool is the public web page Moonton gives organizers. We call the same
addresses the page calls: create a lobby record, then read its current link.
The link changes as the lobby moves create -> room -> battle -> result, so the
site never stores it and always asks for the current one.
"""
import json
import re
import urllib.error
import urllib.parse
import urllib.request

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.shortcuts import redirect
from django.urls import path, reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

BASE = "https://sg-api.mobilelegends.com/matchTools/v1/"
HEADERS = {"Content-Type": "application/json", "X-AppId": "2636539", "X-Lang": "en",
           "Origin": "https://play.mobilelegends.com", "Referer": "https://play.mobilelegends.com/",
           "User-Agent": "Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 Chrome/120 Mobile Safari/537.36"}
ID_RE = re.compile(r"^[0-9a-f]{24}$")
LINK_PREFIX = "https://s.mobilelegends.com/"
STATUS_TEXT = {"create": "лобби ещё не открыто в игре", "room": "лобби открыто, игроки заходят",
               "battle": "игра идёт", "result": "игра сыграна"}
UNAVAILABLE = "Сервис лобби MLBB не ответил. Попробуйте ещё раз через минуту или создайте лобби в игре вручную."


def _call(method, name, payload=None, query=None):
    url = BASE + name + ("?" + urllib.parse.urlencode(query) if query else "")
    data = json.dumps(payload).encode() if payload is not None else None
    request = urllib.request.Request(url, data=data, headers=HEADERS, method=method)
    try:
        with urllib.request.urlopen(request, timeout=8) as response:
            body = json.loads(response.read(200_000).decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, ValueError, OSError):
        raise ValidationError(UNAVAILABLE)
    if not isinstance(body, dict) or body.get("code") != 0 or not isinstance(body.get("data"), dict):
        raise ValidationError(UNAVAILABLE)
    return body["data"]


def create(name):
    """Create a lobby record and return its id."""
    data = _call("POST", "createMatch", {"name": name[:60]})
    lobby_id = str(data.get("_id", ""))
    if not ID_RE.match(lobby_id):
        raise ValidationError(UNAVAILABLE)
    return lobby_id


def current(lobby_id):
    """Current state of a lobby: status, link, closed flag and the last game result."""
    if not ID_RE.match(lobby_id or ""):
        raise ValidationError("У матча нет лобби MLBB.")
    data = _call("GET", "getMatchUrl", query={"matchId": lobby_id})
    link = str(data.get("url") or "")
    battle = data.get("battleData") if isinstance(data.get("battleData"), dict) else {}
    return {"status": str(data.get("status") or ""), "url": link if link.startswith(LINK_PREFIX) else "",
            "open": bool(data.get("isValidate")) and not data.get("isClosed"),
            "win_camp": battle.get("win_camp") or 0, "blue_kills": battle.get("blue_camp_kill") or 0,
            "red_kills": battle.get("red_camp_kill") or 0}


def raw(lobby_id):
    """Full data the tool returns for a lobby (status, link, battle data), kept as the record of a played game."""
    if not ID_RE.match(lobby_id or ""):
        raise ValidationError("У матча нет лобби MLBB.")
    return _call("GET", "getMatchUrl", query={"matchId": lobby_id})


def reusable(lobby_id):
    """A lobby nobody has played in yet can be used again instead of making a new one."""
    if not lobby_id:
        return False
    try:
        state = current(lobby_id)
    except ValidationError:
        return False
    return state["open"] and state["status"] in ("create", "room") and bool(state["url"])


def create_for_match(match, actor):
    """Give the match a fresh lobby and tell both captains. Returns True when a new one was made."""
    from .models import Match
    from .notifications import notify_users

    if not match.active or not match.team_a_id or not match.team_b_id:
        raise ValidationError("Лобби можно создать, когда известны обе команды матча.")
    if match.completed_at:
        raise ValidationError("Матч уже завершён.")
    seen = match.mlbb_lobby_id
    with transaction.atomic():  # a double click must not make two lobbies: the second request waits and sees the first one
        fresh = Match.objects.select_for_update().get(pk=match.pk).mlbb_lobby_id
        if fresh != seen or reusable(fresh):
            match.mlbb_lobby_id = fresh
            return False
        lobby_id = create(f"CQC {match.key} {match.team_a.name} vs {match.team_b.name}")
        Match.objects.filter(pk=match.pk).update(mlbb_lobby_id=lobby_id)
    match.mlbb_lobby_id = lobby_id
    captains = [team.captain_id for team in (match.team_a, match.team_b) if team.captain_id and team.captain_id != actor.pk]
    if captains:
        notify_users(captains, event_key=f"match:{match.pk}:mlbb-lobby:{lobby_id}",
                     title=f"Лобби матча {match.key} создано",
                     body=f"{match.team_a.name} — {match.team_b.name}. Откройте страницу матча с телефона и нажмите «Войти в лобби».",
                     path=reverse("match_detail", args=[match.pk]))
    return True


def _match_for(request, match_id, captains_only=False):
    from .match_views import access_for, get_match
    from .roles import can_manage_matches

    match = get_match(match_id)
    allowed, captain_team = access_for(match, request.user)
    if not allowed or (captains_only and not (can_manage_matches(request.user) or captain_team)):
        raise PermissionDenied("Лобби доступно только участникам этого матча.")
    return match


@never_cache
@require_POST
@login_required
def lobby_create(request, match_id):
    target = request.POST.get("next", "")
    if not (target.startswith("/console/") and not target.startswith("//") and "\\" not in target
            and url_has_allowed_host_and_scheme(target, allowed_hosts={request.get_host()}, require_https=request.is_secure())):
        target = ""
    match = _match_for(request, match_id, captains_only=True)
    try:
        made = create_for_match(match, request.user)
        messages.success(request, "Лобби создано. Нажмите «Войти в лобби» с телефона, на котором установлена игра."
                         if made else "Лобби уже создано и ещё не сыграно. Нажмите «Войти в лобби».")
    except ValidationError as exc:
        for message in exc.messages:
            messages.error(request, message)
    return redirect(target or reverse("match_detail", args=[match_id]) + "#lobby")


@never_cache
@require_GET
@login_required
def lobby_open(request, match_id):
    match = _match_for(request, match_id)
    try:
        state = current(match.mlbb_lobby_id)
        if not state["open"] or not state["url"] or state["status"] in ("battle", "result"):
            raise ValidationError("Это лобби уже закрыто: " + STATUS_TEXT.get(state["status"], "оно недоступно")
                                  + ". Для следующей игры капитан или судья создаёт новое.")
    except ValidationError as exc:
        for message in exc.messages:
            messages.error(request, message)
        return redirect(reverse("match_detail", args=[match_id]) + "#lobby")
    return redirect(state["url"])


def lobby_context(match, private_access):
    """What the match page shows about the lobby; never raises."""
    if not private_access or not match.mlbb_lobby_id:
        return None
    try:
        state = current(match.mlbb_lobby_id)
    except ValidationError:
        return {"text": "состояние лобби сейчас недоступно", "joinable": True}
    joinable = state["open"] and bool(state["url"]) and state["status"] in ("create", "room")
    return {"text": STATUS_TEXT.get(state["status"], "лобби закрыто") if state["open"] else "лобби закрыто", "joinable": joinable}


urlpatterns = [
    path("matches/<int:match_id>/lobby/create/", lobby_create, name="match_lobby_create"),
    path("matches/<int:match_id>/lobby/", lobby_open, name="match_lobby_open"),
]
