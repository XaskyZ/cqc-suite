# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
"""Sign in with Discord (OAuth2 authorization code, scope `identify`) - an alternative to the Telegram login.

begin (POST, CSRF) stores a random `state` in the server-side session and redirects to Discord; the callback
accepts only that state, exchanges the code server-to-server and reads /users/@me. Purpose `login` signs in or
creates a Discord-only account (never matched to an existing account by name); purpose `link` attaches Discord
to the signed-in account. Same post-login routing as the Telegram login (team invite, personal link, profile).
"""
import json
import logging
import secrets
import urllib.error
import urllib.parse
import urllib.request
import uuid

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model, login
from django.db import IntegrityError, transaction
from django.shortcuts import redirect
from django.utils.crypto import constant_time_compare
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

from .models import DiscordIdentity, GameAccount
from .telegram_auth import _valid_return_token, _valid_team_token

logger = logging.getLogger(__name__)
SESSION_KEY = "discord_auth"
AUTHORIZE_URL = "https://discord.com/oauth2/authorize"
TOKEN_URL = "https://discord.com/api/oauth2/token"
ME_URL = "https://discord.com/api/users/@me"
USER_AGENT = "CQC-Tournament (https://cqc.kz, 1.0)"


class DiscordError(Exception):
    """`public` errors are shown to the visitor as is; the rest become a generic message and are logged."""

    def __init__(self, text, public=False):
        super().__init__(text)
        self.text, self.public = text, public


def available():
    return bool(getattr(settings, "DISCORD_CLIENT_ID", "") and getattr(settings, "DISCORD_CLIENT_SECRET", ""))


def redirect_uri():
    return settings.PUBLIC_BASE_URL.rstrip("/") + "/auth/discord/callback/"


def _post_form(url, data):
    req = urllib.request.Request(url, data=urllib.parse.urlencode(data).encode(), method="POST",
                                 headers={"Content-Type": "application/x-www-form-urlencoded", "User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=10) as response:
            return json.load(response)
    except (urllib.error.URLError, ValueError, TimeoutError) as exc:
        raise DiscordError("token exchange failed") from exc


def _get_json(url, token):
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}", "User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=10) as response:
            return json.load(response)
    except (urllib.error.URLError, ValueError, TimeoutError) as exc:
        raise DiscordError("profile request failed") from exc


def fetch_profile(code):
    """Exchange the authorization code and return the Discord user dict (id, username, global_name, avatar)."""
    token = _post_form(TOKEN_URL, {"client_id": settings.DISCORD_CLIENT_ID, "client_secret": settings.DISCORD_CLIENT_SECRET,
                                   "grant_type": "authorization_code", "code": code, "redirect_uri": redirect_uri()})
    access = token.get("access_token") if isinstance(token, dict) else None
    if not access:
        raise DiscordError("no access token")
    me = _get_json(ME_URL, access)
    if not isinstance(me, dict) or not str(me.get("id", "")).isdigit():
        raise DiscordError("bad profile")
    return me


def _fields(me):
    return {"username": str(me.get("username") or "")[:64], "global_name": str(me.get("global_name") or "")[:100],
            "avatar": str(me.get("avatar") or "")[:100]}


def resolve_user(me, purpose, current_user=None):
    """Return the user to sign in. Raises DiscordError with a buyer-facing message on conflicts."""
    discord_id = int(me["id"])
    fields = _fields(me)
    with transaction.atomic():
        identity = DiscordIdentity.objects.select_for_update().select_related("user").filter(discord_id=discord_id).first()
        if purpose == "link":
            user = get_user_model().objects.select_for_update().get(pk=current_user.pk)
            own = DiscordIdentity.objects.filter(user=user).first()
            if (identity and identity.user_id != user.pk) or (own and own.discord_id != discord_id):
                raise DiscordError("Этот Discord уже связан с другим аккаунтом, или к вашему аккаунту привязан другой Discord. "
                                   "Автоматическое объединение запрещено.", public=True)
        elif identity:
            user = identity.user
            if not user.is_active:
                raise DiscordError("Аккаунт недоступен.", public=True)
        else:
            user = get_user_model().objects.create_user(username=f"discord_{uuid.uuid4().hex}", password=None,
                                                        first_name=(fields["global_name"] or fields["username"])[:150])
        try:
            with transaction.atomic():
                if identity:
                    for key, value in fields.items():
                        setattr(identity, key, value)
                    identity.save(update_fields=list(fields))
                else:
                    DiscordIdentity.objects.create(user=user, discord_id=discord_id, **fields)
        except IntegrityError:
            raise DiscordError("Discord уже связан с аккаунтом. Попробуйте ещё раз.", public=True) from None
        if str(discord_id) in settings.DISCORD_JUDGE_IDS:  # judges named by the organizer get the role on their first sign-in
            from .roles import manager_group
            user.groups.add(manager_group())
    return user


@never_cache
@require_POST
def begin(request):
    if not available():
        messages.error(request, "Вход через Discord пока не настроен.")
        return redirect("login")
    purpose = request.POST.get("purpose", "login")
    if purpose not in ("login", "link") or (purpose == "link") != request.user.is_authenticated:
        purpose = "link" if request.user.is_authenticated else "login"
    team = _valid_team_token(request.POST.get("team_token") or request.session.get("team_return_token"))
    participant = _valid_return_token(request.POST.get("participant_token") or request.session.get("participant_return_token"))
    if team:
        request.session["team_return_token"] = team
    elif participant:
        request.session["participant_return_token"] = participant
    state = secrets.token_urlsafe(32)
    request.session[SESSION_KEY] = {"state": state, "purpose": purpose}
    query = urllib.parse.urlencode({"client_id": settings.DISCORD_CLIENT_ID, "redirect_uri": redirect_uri(), "response_type": "code",
                                    "scope": "identify", "state": state, "prompt": "none"})
    return redirect(f"{AUTHORIZE_URL}?{query}")


@never_cache
@require_GET
def callback(request):
    pending = request.session.pop(SESSION_KEY, None) or {}
    state, code = request.GET.get("state", ""), request.GET.get("code", "")
    if not pending.get("state") or not state or not constant_time_compare(state, pending["state"]):
        messages.error(request, "Запрос входа через Discord устарел. Начните заново.")
        return redirect("login")
    if request.GET.get("error") or not code:
        messages.info(request, "Вход через Discord отменён.")
        return redirect("login")
    purpose = pending.get("purpose", "login")
    if purpose == "link" and not request.user.is_authenticated:
        messages.error(request, "Сначала войдите в аккаунт, к которому нужно привязать Discord.")
        return redirect("login")
    try:
        me = fetch_profile(code)
        user = resolve_user(me, purpose, request.user if purpose == "link" else None)
    except DiscordError as exc:
        if not exc.public:
            logger.warning("discord auth failed: %s", exc.text)
        messages.error(request, exc.text if exc.public else "Discord не ответил. Попробуйте ещё раз.")
        return redirect("login" if purpose == "login" else "captain")
    if purpose == "login":
        login(request, user, backend="django.contrib.auth.backends.ModelBackend")
        messages.success(request, "Discord подтверждён. Вы вошли в аккаунт.")
    else:
        messages.success(request, "Discord привязан к аккаунту.")
    try:  # league slots and the game account confirmed by the CQC Discord bot
        from league.identity import link_user
        link_user(user)
    except Exception:  # noqa: BLE001 - sign-in must not fail because of the league
        logger.warning("league link on discord sign-in failed", exc_info=True)
    team_token = _valid_team_token(request.session.get("team_return_token"))
    token = _valid_return_token(request.session.get("participant_return_token"))
    if not GameAccount.objects.filter(user=user).exists():
        return redirect("game_account")
    if team_token:
        return redirect("team_join", invite_token=team_token)
    if token:
        return redirect("participant", token=token)
    return redirect("captain")
