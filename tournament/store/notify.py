# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
"""Order notifications (staff Telegram + customer). Best effort, never raises."""
import logging

from django.conf import settings
from django.utils import timezone

from arena.models import TelegramIdentity
from arena.telegram import TelegramClient, TelegramError

from .models import Order, StoreSettings

logger = logging.getLogger(__name__)
S = Order.Status

CUSTOMER_TEXT = {
    S.PAID: "Оплата подтверждена, заказ {code} передан на выдачу.",
    S.DELIVERED: "Заказ {code} выдан. Алмазы зачислены на аккаунт.",
    S.REFUNDED: "По заказу {code} оформлен возврат.",
    S.CANCELLED: "Заказ {code} отменён.",
    S.FAILED: "Возникла проблема с выдачей заказа {code}. Мы разбираемся и скоро свяжемся с вами.",
    S.EXPIRED: "Время оплаты заказа {code} истекло. Если вы уже оплатили, напишите нам.",
}


class StoreClient(TelegramClient):
    METHODS = TelegramClient.METHODS | {"setChatMenuButton"}


def make_client(timeout=5):
    if settings.STORE_BOT_TOKEN:
        from .webhook import StoreBotClient
        return StoreBotClient(timeout=timeout)
    return StoreClient(timeout=timeout)


def _enabled():
    return (not settings.DEMO_MODE and bool(settings.TELEGRAM_BOT_TOKEN)
            and StoreSettings.load().notify_staff_telegram)


def _send(client, chat_id, text, markup=None, html=False):
    payload = {"chat_id": chat_id, "text": text, "disable_web_page_preview": True}
    if html:
        payload["parse_mode"] = "HTML"
    if markup:
        payload["reply_markup"] = {"inline_keyboard": markup}
    try:
        client.call("sendMessage", **payload)
        return
    except TelegramError:
        pass
    # The separate store bot can only write to people who started it; everyone else hears from the tournament bot
    # (its webhook runs the same store handlers, so the desk buttons work there too).
    if getattr(client, "is_store_bot", False) and settings.TELEGRAM_BOT_TOKEN:
        try:
            StoreClient(timeout=5).call("sendMessage", **payload)
            return
        except TelegramError:
            pass
    logger.warning("store notify failed")


def order_changed(order_id, before, after, client=None):
    try:
        if not _enabled():
            return None
        from .bot import order_buttons, order_line
        order = Order.objects.select_related("product", "user").get(pk=order_id)
        client = client or make_client()
        if after in (S.PAYMENT_REVIEW, S.PAID):
            text = desk_text(order, after)
            markup = order_buttons(order)
            for tid in _operator_ids():
                _send(client, tid, text, markup, html=True)
        if after == S.FAILED:
            reason = _last_note(order)
            text = f"Ошибка выдачи\n{order_line(order)}\nПричина: {reason or '—'}"
            for tid in _staff_ids():
                _send(client, tid, text)
        template = CUSTOMER_TEXT.get(after)
        if before == S.PAYMENT_REVIEW and after == S.AWAITING_PAYMENT:
            template = "Оплата заказа {code} не подтверждена. Причина: " + (_last_note(order) or "не указана")                 + ". Проверьте номер операции и отправьте снова."
        if template and order.user_id:
            identity = TelegramIdentity.objects.filter(user_id=order.user_id).first()
            if identity:
                from . import stickers
                stickers.send(client, identity.telegram_id, {S.PAID: "paid", S.DELIVERED: "delivered"}.get(after, ""))
                _send(client, identity.telegram_id, template.replace("{code}", order.code))
    except Exception:  # noqa: BLE001
        logger.warning("store order notification failed", exc_info=True)
    return None


def pay_window(order):
    """When the Kaspi payment was made: after the order was created and before the buyer pressed «I paid»."""
    start, end = timezone.localtime(order.created_at), timezone.localtime(order.payment_submitted_at or timezone.now())
    if start.date() == end.date():
        return f"{start:%d.%m} {start:%H:%M}–{end:%H:%M}"
    return f"{start:%d.%m %H:%M} – {end:%d.%m %H:%M}"


def _same_amount_note(order):
    from html import escape
    from .services import same_amount_orders
    others = same_amount_orders(order)
    if not others:
        return ""
    listed = ", ".join(f"{escape(o.code)} ({timezone.localtime(o.payment_submitted_at):%H:%M}, {o.get_status_display().lower()})"
                       for o in others[:5])
    return (f"\n⚠️ Рядом по времени ещё {len(others)} заказ(а) на ту же сумму: {listed}. "
            "Сверьте, сколько платежей на эту сумму пришло в Kaspi.")


def desk_text(order, status):
    """Message for the manual desk; values the operator copies are in <code> (tap to copy in Telegram)."""
    from html import escape
    product = escape(", ".join(f"{p.title_ru or p.code} ×{q}" for p, q in order.lines()))
    if status == S.PAYMENT_REVIEW:
        return (f"💳 <b>Проверьте оплату в Kaspi</b> · {escape(order.code)}\n"
                f"Сумма: <b>{order.amount_kzt} ₸</b>\n"
                f"Время платежа: <b>{pay_window(order)}</b>\n"
                + (f"№ квитанции: <code>{escape(order.payment_reference)}</code>\n" if order.payment_reference else "")
                + f"Товар: {product}" + (f"\nЕщё с кошелька: {order.wallet_kzt} ₸ (проверять не нужно)" if order.wallet_kzt else "")
                + _same_amount_note(order))
    nick = f"\nНик: {escape(order.nickname)}" if order.nickname else ""
    return (f"💎 <b>Пополните вручную</b> · {escape(order.code)}\n"
            f"Товар: <b>{product}</b>\n"
            f"ID: <code>{escape(order.game_id)}</code>\n"
            f"Zone: <code>{escape(order.zone_id)}</code>{nick}\n"
            f"Оплачено: {order.amount_kzt} ₸" + (f" + кошелёк {order.wallet_kzt} ₸" if order.wallet_kzt else "") + "\n"
            f"После пополнения нажмите «✅ Пополнил» — игрок получит уведомление.")


def _operator_ids():
    """Store desk: the store_operator group (tournament organizers are not part of it)."""
    from .access import OPERATOR_GROUP
    return list(TelegramIdentity.objects.filter(user__is_active=True, user__groups__name=OPERATOR_GROUP)
                .values_list("telegram_id", flat=True).distinct())


def _staff_ids():
    return _operator_ids()


def _last_note(order):
    event = order.events.filter(action="status").exclude(note="").order_by("-created_at", "-pk").first()
    return event.note if event else ""


def _queue_state():
    from django.db.models import Sum
    from .models import SupplierLedger
    # both values are Smile Coins
    queued = Order.objects.filter(status__in=[S.PAID, S.PURCHASING]).select_related("product")
    cost = sum(o.cost_coins() or 0 for o in queued)
    balance = SupplierLedger.objects.aggregate(s=Sum("amount_coins"))["s"] or 0
    return balance, cost


def low_balance_check(client=None):
    """Staff alert when the Smile One balance does not cover the queued cost. Best effort."""
    try:
        if not _enabled():
            return False
        balance, cost = _queue_state()
        if balance >= cost:
            return False
        from . import coins
        client = client or make_client()
        text = (f"Баланс магазина (Smile One) {coins.fmt(balance)} {coins.UNIT} меньше стоимости очереди "
                f"{coins.fmt(cost)} {coins.UNIT}. Пополните баланс.")
        for tid in _staff_ids():
            _send(client, tid, text)
        return True
    except Exception:  # noqa: BLE001
        logger.warning("store low balance alert failed")
        return False


def stale_orders_alert(minutes=30, client=None):
    """Staff alert about paid orders waiting longer than `minutes`; throttled via cache."""
    try:
        if not _enabled():
            return 0
        from datetime import timedelta
        from django.core.cache import cache
        from django.utils import timezone
        limit = timezone.now() - timedelta(minutes=minutes)
        n = Order.objects.filter(status=S.PAID, payment_confirmed_at__lte=limit).count()
        if not n or not cache.add("store-stale-alert", 1, minutes * 60):
            return 0
        client = client or make_client()
        for tid in _staff_ids():
            _send(client, tid, f"Заказов ждут закупки более {minutes} мин: {n}.")
        return n
    except Exception:  # noqa: BLE001
        logger.warning("store stale alert failed")
        return 0
