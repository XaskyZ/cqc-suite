# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
"""Stickers at key moments of the store bot. Best effort: never raises, private chats only.

file_ids are bot-specific, so they are resolved at runtime via getStickerSet and cached in BotState
(`sticker:<moment>`); a failed sendSticker drops the cache once and re-resolves.
Packs are public generic ones (the competitor's bot uses no stickers, so nothing is copied from it).
"""
import logging

from arena.models import BotState
from arena.telegram import TelegramError

logger = logging.getLogger(__name__)

STICKERS_ENABLED = True
KEY_PREFIX = "sticker:"

# moment -> (candidate pack short names, emoji to look for)
MOMENTS = {
    "welcome": (("UtyaDuck", "HotCherry"), "👋"),
    "order_created": (("UtyaDuck", "HotCherry"), "👍"),
    "paid": (("UtyaDuck", "HotCherry"), "🤑"),
    "delivered": (("UtyaDuck", "HotCherry"), "🥳"),
}


def _resolve(client, moment):
    packs, emoji = MOMENTS[moment]
    fallback = None
    for pack in packs:
        try:
            stickers = (client.call("getStickerSet", name=pack) or {}).get("stickers") or []
        except TelegramError:
            continue
        for s in stickers:
            if s.get("file_id"):
                fallback = fallback or s["file_id"]
                if s.get("emoji") == emoji:
                    return s["file_id"]
    return fallback


def send(client, chat_id, moment):
    """Send the moment's sticker. Returns True if sent."""
    try:
        if not STICKERS_ENABLED or moment not in MOMENTS or not chat_id or int(chat_id) <= 0:
            return False
        methods = getattr(client, "METHODS", ())
        if "sendSticker" not in methods or "getStickerSet" not in methods:
            return False
        key = KEY_PREFIX + moment
        row = BotState.objects.filter(key=key).first()
        file_id = row.value if row else None
        for attempt in (0, 1):
            if not file_id:
                file_id = _resolve(client, moment)
                if not file_id:
                    return False
                BotState.objects.update_or_create(key=key, defaults={"value": file_id})
            try:
                client.call("sendSticker", chat_id=chat_id, sticker=file_id)
                return True
            except TelegramError:
                if attempt:
                    return False
                BotState.objects.filter(key=key).delete()
                file_id = None
    except Exception:  # noqa: BLE001
        logger.warning("store sticker failed")
    return False
