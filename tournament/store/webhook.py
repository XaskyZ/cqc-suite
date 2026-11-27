# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
"""Separate Telegram bot for the diamond store (STORE_BOT_TOKEN).

Same handlers as the store part of the tournament bot (store.bot / store.bot_shop), its own webhook:
POST /store/telegram/webhook/ with X-Telegram-Bot-Api-Secret-Token = store_webhook_secret().
The secret is derived from the token, so only one value has to be configured on the host.
Each update is handled at most once (receipt in BotState written before processing).
"""
import hashlib
import hmac
import json
import logging

from django.conf import settings
from django.db import IntegrityError, transaction
from django.http import JsonResponse
from django.urls import path
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from arena.models import BotState
from arena.telegram import TelegramClient, TelegramError

logger = logging.getLogger(__name__)
MAX_BODY_BYTES = 64 * 1024
RECEIPT_PREFIX = "store_tg_done:"
METHODS = frozenset({"sendMessage", "answerCallbackQuery", "editMessageText", "editMessageReplyMarkup",
                     "setChatMenuButton", "setMyCommands", "getWebhookInfo", "setWebhook", "getMe", "sendSticker", "getStickerSet"})


def store_webhook_secret(token=None):
    token = token if token is not None else settings.STORE_BOT_TOKEN
    if not token:
        return ""
    return hmac.new(token.encode(), b"cqc-store-webhook", hashlib.sha256).hexdigest()[:48]


class StoreBotClient(TelegramClient):
    METHODS = METHODS
    is_store_bot = True

    def __init__(self, timeout=10):
        super().__init__(token=settings.STORE_BOT_TOKEN, timeout=timeout)


def welcome(client, chat):
    base = settings.PUBLIC_BASE_URL.rstrip("/")
    payload = {"chat_id": chat, "disable_web_page_preview": True,
               "text": "💎 CQC Store — алмазы Mobile Legends\n\nВыберите пакет, оплатите через Kaspi, укажите номер операции — "
                       "мы проверим оплату и пополним ваш аккаунт по ID.",
               "reply_markup": {"inline_keyboard": [
                   [{"text": "💎 Купить алмазы", "callback_data": "sh:home"}],
                   [{"text": "🛍 Открыть магазин", "web_app": {"url": f"{base}/store/app/"}}]]}}
    payload["text"] += "\n\nМои заказы — /myorders"
    try:
        client.call("sendMessage", **payload)
    except TelegramError:
        logger.warning("store bot welcome failed")


def process(update, client):
    from .bot import handle_update
    if handle_update(update, client):
        return
    message = update.get("message") or {}
    chat = (message.get("chat") or {}).get("id")
    if chat and (message.get("chat") or {}).get("type", "private") == "private":
        welcome(client, chat)  # /start and anything unrecognised


def _response(status):
    response = JsonResponse({"ok": status == 200}, status=status)
    response["Cache-Control"] = "no-store"
    return response


@csrf_exempt
@require_POST
def store_webhook(request):
    secret = store_webhook_secret()
    if not secret:
        return _response(503)
    supplied = request.headers.get("X-Telegram-Bot-Api-Secret-Token", "")
    if not hmac.compare_digest(supplied.encode("utf-8"), secret.encode("ascii")):
        return _response(403)
    raw = request.read(MAX_BODY_BYTES + 1)
    if len(raw) > MAX_BODY_BYTES:
        return _response(413)
    try:
        update = json.loads(raw)
    except (ValueError, UnicodeError, RecursionError):
        return _response(400)
    if not isinstance(update, dict) or type(update.get("update_id")) is not int:
        return _response(400)
    try:
        with transaction.atomic():
            _, created = BotState.objects.get_or_create(key=f"{RECEIPT_PREFIX}{update['update_id']}", defaults={"value": "1"})
    except IntegrityError:
        created = False
    if not created:
        return _response(200)
    try:
        process(update, StoreBotClient())
    except Exception:  # noqa: BLE001 - never make Telegram retry a half-handled update; never log token URLs
        logger.warning("store bot update failed")
    return _response(200)


urlpatterns = [path("telegram/webhook/", store_webhook, name="store_telegram_webhook")]
