# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
"""Buyer-facing wording and lazy order expiry, shared by the site, the bot and the Mini App.

Presentation only: every status change still goes through services.transition().
"""
from django.core.exceptions import ValidationError
from django.utils import timezone

from . import services
from .models import Order, Product

S = Order.Status
REVIEW_MINUTES = 30

ID_HELP = ("Где найти: в игре нажмите на аватар в левом верхнем углу. Под ником написано «ID: 123456789 (1234)» — "
           "первое число это Game ID, число в скобках — Zone ID.")
REFERENCE_HELP = ("Номер операции — это «№ квитанции» (номер чека) в чеке Kaspi: "
                  "откройте платёж в истории Kaspi и скопируйте номер.")
CASHBOX_NOTE = ("В Kaspi платёж может называться «Участие в турнире» — так и должно быть: "
                "магазин и турнир CQC принимают оплату через одну кассу.")
BONUS_NOTE = ("Двойной бонус начисляется только при первой покупке этого пакета на игровом аккаунте. "
              "Если бонус уже использован, игра зачислит обычный пакет без удвоения.")
NICK_UNCHECKED = "Ник не удалось проверить автоматически — внимательно сверьте ID и Zone ID."


def bonus_note(product):
    return BONUS_NOTE if product.kind == Product.Kind.BONUS else ""


def pay_steps(amount):
    return [f"Откройте ссылку Kaspi Pay и оплатите ровно {amount} ₸ одним платежом. {CASHBOX_NOTE}",
            f"Сразу после оплаты нажмите «Я оплатил» — оператор найдёт платёж по сумме и времени, обычно до {REVIEW_MINUTES} минут."]


def is_overdue(order, now=None):
    return order.status == S.AWAITING_PAYMENT and bool(order.expires_at) and (now or timezone.now()) >= order.expires_at


def settle_expiry(order):
    """Nothing expires orders on a schedule, so an overdue order is expired when its buyer next looks at it."""
    if not is_overdue(order):
        return order
    try:
        return services.transition(order, S.EXPIRED, role="system", note="Истекло время оплаты")
    except ValidationError:  # changed concurrently
        return Order.objects.select_related("product").get(pk=order.pk)


def settle_user(user):
    for order in Order.objects.filter(user=user, status=S.AWAITING_PAYMENT, expires_at__lte=timezone.now()):
        settle_expiry(order)


def next_step(order, cfg):
    """One or two sentences: what happens now and what the buyer should do."""
    st = order.status
    if st == S.AWAITING_PAYMENT:
        until = f" до {timezone.localtime(order.expires_at):%H:%M}" if order.expires_at else ""
        return f"Оплатите заказ{until} и нажмите «Я оплатил»."
    if st == S.PAYMENT_REVIEW:
        return (f"Оператор проверяет оплату — обычно до {REVIEW_MINUTES} минут. Делать ничего не нужно: "
                "после проверки мы купим пакет и отправим его на ваш аккаунт.")
    if st in (S.PAID, S.PURCHASING):
        eta = f" Срок выдачи: {cfg.delivery_eta_text}." if cfg.delivery_eta_text else ""
        return f"Оплата подтверждена, отправляем пакет на аккаунт {order.game_id} ({order.zone_id}).{eta}"
    if st == S.DELIVERED:
        return "Пакет отправлен на ваш аккаунт. Если алмазы не появились — перезайдите в игру; если их всё равно нет, напишите в поддержку."
    if st == S.FAILED:
        return "Возникла проблема с выдачей. Мы уже разбираемся и свяжемся с вами — повторно оплачивать не нужно."
    if st == S.EXPIRED:
        return "Время на оплату истекло. Если вы уже оплатили — сообщите номер квитанции, оператор проверит. Если нет — создайте новый заказ."
    if st == S.CANCELLED:
        return "Заказ отменён. Если вы успели его оплатить, напишите в поддержку."
    if st == S.REFUNDED:
        return "По заказу оформлен возврат."
    return ""
