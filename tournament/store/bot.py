# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
"""Store commands/callbacks for the shared Telegram bot (staff only during closed preview).

handle_update(update, client) -> True if the update was a store update and was handled.
"""
import logging
import uuid

from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError

from arena.models import TelegramIdentity
from arena.telegram import TelegramClient, TelegramError

from . import bot_shop, services
from .access import is_store_operator
from .models import Order

logger = logging.getLogger(__name__)
S = Order.Status
COMMANDS = {"/shop", "/orders", "/queue"}
# the shared client has a method allow-list; extend it with the edit methods the store bot needs
TelegramClient.METHODS = frozenset(TelegramClient.METHODS) | {"editMessageText", "editMessageReplyMarkup", "setMyCommands"}


def _base():
    return settings.PUBLIC_BASE_URL.rstrip("/")


def staff_user(telegram_id):
    identity = TelegramIdentity.objects.select_related("user").filter(telegram_id=telegram_id).first()
    if identity and is_store_operator(identity.user):
        return identity.user
    return None


def order_line(order):
    return f"{order.code} · {order.summary} · {order.amount_kzt} ₸ · {order.get_status_display()}"


def _stamp(order):
    return int(order.payment_submitted_at.timestamp()) if order.payment_submitted_at else 0


REJECT_NOTE = "Оплата не найдена в Kaspi"
MANUAL_NOTE = "Пополнено вручную по ID"


def order_buttons(order):
    """Manual desk: check the transfer in Kaspi, then top up the player's ID by hand."""
    if order.status == S.PAYMENT_REVIEW:
        return [[{"text": "✅ Оплата пришла", "callback_data": f"st:pay:{order.pk}:{_stamp(order)}"}],
                [{"text": "❌ Оплаты нет", "callback_data": f"st:rej:{order.pk}:{_stamp(order)}"}]]
    if order.status in (S.PAID, S.PURCHASING):
        return [[{"text": "✅ Пополнил", "callback_data": f"st:give:{order.pk}"}]]
    return []


def _send(client, chat_id, text, markup=None):
    payload = {"chat_id": chat_id, "text": text, "disable_web_page_preview": True}
    if markup:
        payload["reply_markup"] = {"inline_keyboard": markup}
    try:
        client.call("sendMessage", **payload)
    except TelegramError:
        logger.warning("store sendMessage failed")


def _answer(client, query, text):
    try:
        client.call("answerCallbackQuery", callback_query_id=query["id"], text=text[:200])
    except TelegramError:
        logger.warning("store answerCallbackQuery failed")


def _command(message, client):
    sender = (message.get("from") or {}).get("id")
    chat = (message.get("chat") or {}).get("id")
    parts = (message.get("text") or "").split()
    if not parts or not sender or not chat:
        return False
    cmd = parts[0].split("@")[0].lower()
    if cmd not in COMMANDS or not staff_user(sender):
        return False
    if cmd == "/shop":
        _send(client, chat, "Магазин алмазов (закрытый предпросмотр).", [
            [{"text": "Открыть магазин", "web_app": {"url": f"{_base()}/store/app/"}}],
            [{"text": "💎 Купить алмазы", "callback_data": "sh:home"}],
            [{"text": "Сайт магазина", "url": f"{_base()}/store/"}]])
    elif cmd == "/orders":
        orders = list(Order.objects.select_related("product").order_by("-created_at")[:10])
        _send(client, chat, "\n".join(order_line(o) for o in orders) or "Заказов пока нет.")
    else:
        orders = list(Order.objects.select_related("product").filter(status__in=[S.PAID, S.PURCHASING]).order_by("created_at")[:20])
        _send(client, chat, "\n".join(f"{order_line(o)} · {o.game_id} ({o.zone_id})" for o in orders[:20]) or "Очередь закупки пуста.")
    return True


def _callback(query, client):
    data = query.get("data") or ""
    if not data.startswith("st:"):
        return False
    user = staff_user((query.get("from") or {}).get("id"))
    if not user:
        return False
    chat = ((query.get("message") or {}).get("chat") or {}).get("id") or query["from"]["id"]
    stamp = None
    try:
        parts = data.split(":")
        action, pk = parts[1], uuid.UUID(parts[2])
        if action in ("pay", "rej"):
            stamp = int(parts[3])
    except (ValueError, IndexError):
        _answer(client, query, "Некорректное действие.")
        return True
    if action == "done":
        _answer(client, query, "Укажите номер Smile One в кабинете.")
        _send(client, chat, "Завершите выдачу в кабинете закупки:", [[{"text": "Закупка", "url": f"{_base()}/store/admin/purchasing/"}]])
        return True
    if action not in ("pay", "rej", "buy", "give"):
        _answer(client, query, "Неизвестное действие.")
        return True
    try:
        if action in ("pay", "rej"):
            cur = Order.objects.filter(pk=pk).values_list("payment_submitted_at", flat=True).first()
            if cur is None or int(cur.timestamp()) != stamp:
                raise ValidationError("Оплата изменилась или уже обработана.")
            if action == "pay":
                order = services.confirm_payment(pk, user, cur.isoformat())
            else:
                if Order.objects.filter(pk=pk).values_list("status", flat=True).first() != S.PAYMENT_REVIEW:
                    raise ValidationError("Заказ уже обработан.")
                order = services.transition(pk, S.AWAITING_PAYMENT, actor=user, note=REJECT_NOTE)
        elif action == "give":
            order = services.transition(pk, S.DELIVERED, actor=user, note=MANUAL_NOTE)
        else:
            order = services.transition(pk, S.PURCHASING, actor=user)
    except (ValidationError, PermissionDenied, Order.DoesNotExist) as exc:
        msg = exc.messages[0] if isinstance(exc, ValidationError) else "Действие недоступно или уже выполнено."
        _answer(client, query, msg)
        _strip_buttons(client, query)
        return True
    _answer(client, query, f"{order.code}: {order.get_status_display()}")
    who = f"@{(query.get('from') or {}).get('username') or user.username}"
    done = {"pay": "✅ оплата подтверждена", "rej": "❌ оплата отклонена", "give": "✅ пополнено"}.get(action, "✔ подтвердил")
    _edit(client, query, f"{(query.get('message') or {}).get('text', order.code)}\n{done} — {who}")
    return True


def _msg_ids(query):
    m = query.get("message") or {}
    return (m.get("chat") or {}).get("id"), m.get("message_id")


def _strip_buttons(client, query):
    chat, mid = _msg_ids(query)
    if chat and mid:
        try:
            client.call("editMessageReplyMarkup", chat_id=chat, message_id=mid, reply_markup={"inline_keyboard": []})
        except TelegramError:
            logger.warning("store editMessageReplyMarkup failed")


def _edit(client, query, text):
    chat, mid = _msg_ids(query)
    if not (chat and mid):
        return
    try:
        client.call("editMessageText", chat_id=chat, message_id=mid, text=text[:4000], reply_markup={"inline_keyboard": []})
    except TelegramError:
        logger.warning("store editMessageText failed")


def handle_update(update, client):
    try:
        if bot_shop.handle(update, client):
            return True
        if update.get("message"):
            return _command(update["message"], client)
        if update.get("callback_query"):
            return _callback(update["callback_query"], client)
    except Exception as exc:  # noqa: BLE001 - never break the cashier bot
        if type(exc).__name__ == "WebhookBusy":  # lease lost: the webhook must answer 503 so Telegram retries
            raise
        logger.exception("store bot failure")
    return False
