# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
"""Order state machine. All status changes go through `transition()` (row-locked, journaled).

Flow: awaiting -> review (customer presses «I paid»; the Kaspi receipt number is optional) -> paid (staff confirms) -> purchasing.
Staff match a payment in Kaspi by amount and time (owner, 25.11.2026): it was made between the order creation and «I paid».
(staff opened supplier) -> delivered. Side exits: cancelled, expired, refunded, failed.
Manual issue (ручная выдача): staff create an order with channel=admin and may jump straight to
delivered with a note; it is still journaled.
"""
import re
from datetime import timedelta

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Max
from django.utils import timezone

from . import coins
from .models import Order, OrderEvent, OrderItem, Product, StoreSettings, SupplierLedger

S = Order.Status

# (from, to) -> who may do it: "customer", "staff" or "system"
ALLOWED = {
    (S.AWAITING_PAYMENT, S.PAYMENT_REVIEW): {"customer", "staff"},
    (S.AWAITING_PAYMENT, S.CANCELLED): {"customer", "staff"},
    (S.AWAITING_PAYMENT, S.EXPIRED): {"system", "staff"},
    (S.AWAITING_PAYMENT, S.PAID): {"staff", "system"},  # system: only a fully wallet-paid order
    (S.EXPIRED, S.PAYMENT_REVIEW): {"staff"},  # late payment
    (S.EXPIRED, S.PAID): {"staff"},
    (S.PAYMENT_REVIEW, S.PAID): {"staff"},
    (S.PAYMENT_REVIEW, S.AWAITING_PAYMENT): {"staff"},  # reference rejected, customer may resubmit
    (S.PAYMENT_REVIEW, S.CANCELLED): {"staff"},
    (S.PAID, S.PURCHASING): {"staff", "system"},
    (S.PAID, S.DELIVERED): {"staff"},
    (S.PAID, S.REFUNDED): {"staff"},
    (S.PURCHASING, S.DELIVERED): {"staff", "system"},
    (S.PURCHASING, S.PAID): {"staff"},  # purchase aborted, back to queue
    (S.PURCHASING, S.FAILED): {"staff", "system"},
    (S.FAILED, S.PURCHASING): {"staff"},
    (S.FAILED, S.REFUNDED): {"staff"},
    (S.FAILED, S.DELIVERED): {"staff"},
    (S.DELIVERED, S.REFUNDED): {"staff"},
}
FINAL = {S.CANCELLED, S.EXPIRED, S.REFUNDED}

_combined = re.compile(r"^\s*(\d{1,30})\s*(?:\(\s*(\d{1,10})\s*\)|[\s:/|,-]+(\d{1,10}))\s*$")


def parse_account(game_id, zone_id=""):
    """Accept '123456789 (1234)', '123456789 1234' or separate fields. Returns (game_id, zone_id)."""
    text, zone = str(game_id or "").strip(), str(zone_id or "").strip()
    match = _combined.match(text)
    if match:
        text, embedded = match.group(1), match.group(2) or match.group(3)
        if zone and zone != embedded:
            raise ValidationError("Zone ID не совпадает с указанным в скобках.")
        zone = embedded
    if not re.fullmatch(r"\d{1,30}", text) or set(text) == {"0"}:
        raise ValidationError("Укажите числовой Game ID.")
    if not re.fullmatch(r"\d{1,10}", zone) or set(zone) == {"0"}:
        raise ValidationError("Укажите числовой Zone ID.")
    return text, zone


STORE_TEAM_GROUP = "store_operator"


def in_store_team(user):
    """Member of the store_operator group. Tournament staff (is_staff) is unrelated to the shop:
    organizers do not see it and store operators do not get the tournament console."""
    return bool(user and user.is_authenticated and user.is_active and user.groups.filter(name=STORE_TEAM_GROUP).exists())


def is_store_admin(user):
    """Who runs the shop: the store_operator group, or a superuser (full access without the group)."""
    return bool(user and user.is_authenticated and user.is_active and (user.is_superuser or in_store_team(user)))


def is_staff(user):
    """Store staff for order transitions and journals. Kept under the old name for callers; the tournament
    is_staff flag no longer grants anything in the shop."""
    return is_store_admin(user)


def can_access_store(user):
    """Closed preview: only the store team until the store is opened publicly."""
    if is_store_admin(user):
        return True
    return StoreSettings.load().public_enabled and bool(user and user.is_authenticated and user.is_active)


def _log(order, actor, action, before, after, note="", data=None):
    OrderEvent.objects.create(order=order, actor=actor if actor and actor.is_authenticated else None,
                              action=action, from_status=before, to_status=after, note=note[:2000], data=data or {})


def _next_number():
    last = Order.objects.select_for_update().aggregate(value=Max("number"))["value"]
    return (last or 0) + 1


MAX_CART_LINES = 10
MAX_CART_UNITS = 20


def _clean_items(items):
    """[(product or pk, qty)] -> [(locked Product, qty)], merged by product, validated."""
    merged = {}
    for product, qty in items:
        pk = product.pk if isinstance(product, Product) else product
        if not isinstance(qty, int) or isinstance(qty, bool) or qty < 1:
            raise ValidationError("Неверное количество.")
        merged[pk] = merged.get(pk, 0) + qty
    if not merged:
        raise ValidationError("Корзина пуста.")
    if len(merged) > MAX_CART_LINES or sum(merged.values()) > MAX_CART_UNITS:
        raise ValidationError(f"Слишком большой заказ: до {MAX_CART_LINES} пакетов и {MAX_CART_UNITS} шт.")
    products = {p.pk: p for p in Product.objects.select_for_update().filter(pk__in=merged)}
    out = []
    for pk, qty in merged.items():
        product = products.get(pk)
        if not product or not product.active:
            raise ValidationError("Этот пакет сейчас недоступен.")
        if qty > product.max_qty:
            raise ValidationError(f"{product.display_title}: не больше {product.max_qty} шт.")
        out.append((product, qty))
    return out


@transaction.atomic
def create_order(*, user, product=None, quantity=1, game_id, zone_id, nickname="", channel=Order.Channel.WEB, actor=None, note="",
                 items=None, use_wallet=False):
    """Single package (`product`, `quantity`) or a cart (`items` = [(product, qty)]). Applies the buyer's best
    one-time discount and, when asked, the wallet; a fully wallet-paid order is paid at once."""
    from . import loyalty
    if not can_access_store(user) and channel != Order.Channel.ADMIN:
        raise PermissionDenied("Магазин пока закрыт.")
    if items is None:
        if product is None:
            raise ValidationError("Выберите пакет.")
        pk = product.pk if isinstance(product, Product) else product
        single = Product.objects.select_for_update().get(pk=pk)
        if not single.active:
            raise ValidationError("Этот пакет сейчас недоступен.")
        if not isinstance(quantity, int) or isinstance(quantity, bool) or not 1 <= quantity <= single.max_qty:
            raise ValidationError(f"Количество: от 1 до {single.max_qty}.")
        lines = [(single, quantity)]
    else:
        lines = _clean_items(items)
    game_id, zone_id = parse_account(game_id, zone_id)
    subtotal = sum(p.price_kzt * q for p, q in lines)
    buyer = user if user and user.is_authenticated else None
    discount, wallet, coupon = (0, 0, None) if channel == Order.Channel.ADMIN else loyalty.take_for_order(buyer, subtotal, use_wallet)
    ttl = StoreSettings.load().order_ttl_minutes
    first, units = lines[0][0], sum(q for _, q in lines)
    for attempt in range(3):
        try:
            with transaction.atomic():
                order = Order.objects.create(
                    number=_next_number(), user=buyer, channel=channel,
                    product=first, quantity=units, unit_price_kzt=first.price_kzt,
                    amount_kzt=subtotal - discount - wallet, discount_kzt=discount, wallet_kzt=wallet,
                    game_id=game_id, zone_id=zone_id,
                    nickname=str(nickname or "")[:100], expires_at=timezone.now() + timedelta(minutes=ttl),
                    staff_note=note[:2000] if channel == Order.Channel.ADMIN else "",
                )
            break
        except IntegrityError:
            if attempt == 2:
                raise
    OrderItem.objects.bulk_create([OrderItem(order=order, product=p, quantity=q, unit_price_kzt=p.price_kzt) for p, q in lines])
    order._lines = lines
    loyalty.bind_order(order, coupon)
    _log(order, actor or user, "created", "", order.status, note,
         {"channel": channel, "subtotal": subtotal, "discount": discount, "wallet": wallet,
          **({"coupon": coupon.source} if coupon else {})})
    if order.amount_kzt == 0:
        order = transition(order, S.PAID, role="system", note="Без оплаты: оплачено с кошелька")
    return order


def lock(order):
    return Order.objects.select_for_update().select_related("product").get(pk=order.pk if isinstance(order, Order) else order)


@transaction.atomic
def transition(order, to_status, *, actor=None, role="staff", note="", **fields):
    """Move an order to `to_status`. `fields` may set: payment_reference, supplier_reference, supplier_cost_coins (Smile Coins)."""
    order = lock(order)
    if role == "staff" and not is_staff(actor):
        raise PermissionDenied("Действие доступно только администратору.")
    if role == "customer" and (not actor or order.user_id != actor.pk):
        raise PermissionDenied("Это не ваш заказ.")
    before = order.status
    if before == S.PURCHASING and to_status == S.PURCHASING:
        raise ValidationError(_claimed_text(order))
    if (before, to_status) not in ALLOWED or role not in ALLOWED[(before, to_status)]:
        raise ValidationError(f"Нельзя перевести заказ из «{order.get_status_display()}» в «{S(to_status).label}».")
    if role == "system" and to_status == S.PAID and order.amount_kzt != 0:
        raise ValidationError("Автоматически оплаченным может быть только заказ, оплаченный с кошелька.")
    if (role == "staff" and before == S.PURCHASING and to_status in (S.PAID, S.FAILED, S.DELIVERED)
            and order.purchased_by_id and actor and order.purchased_by_id != actor.pk and not actor.is_superuser):
        raise ValidationError(_claimed_text(order))
    now = timezone.now()
    update = ["status", "updated_at"]
    if to_status == S.PAYMENT_REVIEW:
        reference = str(fields.get("payment_reference", "")).strip()
        if len(reference) > 120:
            raise ValidationError("Номер операции слишком длинный.")
        if reference and Order.objects.exclude(pk=order.pk).filter(payment_reference=reference).exists():
            raise ValidationError("Этот номер операции уже использован.")
        if order.expires_at and now >= order.expires_at and role == "customer":
            raise ValidationError("Время на оплату истекло. Создайте новый заказ.")
        order.payment_reference, order.payment_submitted_at = reference, now
        update += ["payment_reference", "payment_submitted_at"]
    if to_status == S.AWAITING_PAYMENT and before == S.PAYMENT_REVIEW:
        if not note:
            raise ValidationError("Укажите причину отклонения оплаты.")
        order.payment_reference, order.payment_submitted_at = "", None
        order.expires_at = now + timedelta(minutes=StoreSettings.load().order_ttl_minutes)
        update += ["payment_reference", "payment_submitted_at", "expires_at"]
    if to_status == S.PAID and before in (S.AWAITING_PAYMENT, S.PAYMENT_REVIEW, S.EXPIRED):
        if actor and order.user_id == actor.pk and not actor.is_superuser:
            raise ValidationError("Нельзя подтверждать свой заказ.")
        if before in (S.AWAITING_PAYMENT, S.EXPIRED):
            has_ref = bool(str(fields.get("payment_reference") or "").strip())
            if not has_ref and not note.startswith("Без оплаты:"):
                raise ValidationError("Укажите номер операции или причину в формате «Без оплаты: ...».")
            if before == S.EXPIRED and not note:
                raise ValidationError("Для просроченного заказа укажите комментарий.")
        if "payment_reference" in fields and fields["payment_reference"]:
            order.payment_reference = str(fields["payment_reference"]).strip()[:120]
            update.append("payment_reference")
        order.payment_confirmed_at, order.payment_confirmed_by = now, actor
        update += ["payment_confirmed_at", "payment_confirmed_by"]
    if to_status in (S.PURCHASING, S.DELIVERED) and fields.get("supplier_reference"):
        order.supplier_reference = str(fields["supplier_reference"]).strip()[:120]
        update.append("supplier_reference")
    if fields.get("supplier_cost_coins") is not None:
        order.supplier_cost_coins = coins.to_coins(fields["supplier_cost_coins"])
        update.append("supplier_cost_coins")
    if to_status == S.PURCHASING:
        order.purchased_at, order.purchased_by = now, actor
        update += ["purchased_at", "purchased_by"]
    if to_status == S.DELIVERED:
        if not order.supplier_reference and not note:
            raise ValidationError("Укажите номер заказа Smile One или комментарий к ручной выдаче.")
        if order.quantity > 1 and not note:
            done = units_bought(order)
            if done < order.quantity:
                raise ValidationError(f"Куплено {done} из {order.quantity}. Купите все или укажите комментарий.")
        if order.supplier_reference and order.supplier_cost_coins is None:
            default = order.cost_coins()
            if default is None:
                raise ValidationError("Укажите стоимость закупки, Smile Coins.")
            order.supplier_cost_coins = default
            update.append("supplier_cost_coins")
        if before == S.PAID:
            order.purchased_at, order.purchased_by = order.purchased_at or now, order.purchased_by or actor
            update += ["purchased_at", "purchased_by"]
        order.delivered_at, order.delivered_by = now, actor
        order.manual = order.manual or not order.supplier_reference
        update += ["delivered_at", "delivered_by", "manual"]
    if to_status in (S.REFUNDED, S.FAILED, S.CANCELLED) and role == "staff" and not note:
        raise ValidationError("Укажите причину.")
    order.status = to_status
    try:
        with transaction.atomic():
            order.save(update_fields=list(dict.fromkeys(update)))
    except IntegrityError:
        if "payment_reference" in update:
            raise ValidationError("Этот номер операции уже использован.")
        raise
    from . import loyalty
    loyalty.on_status(order, before, to_status, actor=actor)
    # JSON has no decimals: coin amounts are journaled as strings ("12.5")
    _log(order, actor, "status", before, to_status, note, {
        k: (coins.fmt(order.supplier_cost_coins) if k == "supplier_cost_coins" and v is not None else v)
        for k, v in fields.items() if k != "payment_reference"})
    if to_status == S.REFUNDED:
        _log(order, actor, "refund", before, to_status, note, {
            "amount_kzt": order.amount_kzt, "supplier_cost_coins": coins.fmt(order.supplier_cost_coins or 0),
            "after_delivery": before == S.DELIVERED})
    if to_status == S.DELIVERED and order.supplier_cost_coins and not order.ledger.filter(kind=SupplierLedger.Kind.SPEND).exists():
        SupplierLedger.objects.create(kind=SupplierLedger.Kind.SPEND, amount_coins=-order.supplier_cost_coins, order=order,
                                      note=f"Закупка {order.code}", actor=actor)
        transaction.on_commit(_after_spend)
    transaction.on_commit(lambda: _after_change(order.pk, before, to_status))
    if to_status == S.PAID:
        transaction.on_commit(lambda: _auto_fulfil(order.pk))
    return order


def _claimed_text(order):
    who = order.purchased_by.get_username() if order.purchased_by_id else "другой администратор"
    at = timezone.localtime(order.purchased_at).strftime("%H:%M") if order.purchased_at else "--:--"
    return f"Уже взял(а) {who} в {at}"


def units_bought(order):
    return OrderEvent.objects.filter(order=order, action="bought_unit").count()


def unit_refs(order):
    return [e.data.get("ref", "") for e in OrderEvent.objects.filter(order=order, action="bought_unit")]


@transaction.atomic
def record_unit_purchase(order, actor, ref):
    """Record one bought unit of a multi-unit order (X of N progress)."""
    if not is_staff(actor):
        raise PermissionDenied("Действие доступно только администратору.")
    ref = str(ref or "").strip()[:120]
    if not ref:
        raise ValidationError("Укажите номер заказа Smile One.")
    order = lock(order)
    if order.status != S.PURCHASING:
        raise ValidationError("Заказ не в работе.")
    if order.purchased_by_id and order.purchased_by_id != actor.pk and not actor.is_superuser:
        raise ValidationError(_claimed_text(order))
    done = units_bought(order)
    if done >= order.quantity:
        raise ValidationError("Все единицы уже куплены.")
    _log(order, actor, "bought_unit", order.status, order.status, f"Куплено {done + 1} из {order.quantity}", {"ref": ref})
    return done + 1


SAME_AMOUNT_WINDOW = timedelta(hours=1)


def same_amount_orders(order):
    """Other orders on the same amount paid near this one: the operator must not take one Kaspi payment for two
    orders. Covers orders under review and orders already confirmed."""
    at = order.payment_submitted_at
    if not at or not order.amount_kzt:
        return []
    return list(Order.objects.exclude(pk=order.pk).filter(
        amount_kzt=order.amount_kzt, payment_submitted_at__range=(at - SAME_AMOUNT_WINDOW, at + SAME_AMOUNT_WINDOW),
        status__in=[S.PAYMENT_REVIEW, S.PAID, S.PURCHASING, S.DELIVERED]).order_by("payment_submitted_at"))


@transaction.atomic
def confirm_payment(order, actor, submitted_stamp, reference=None):
    """Confirm a payment under review; the stamp (payment_submitted_at iso) guards against stale decisions."""
    order = lock(order)
    if order.status != S.PAYMENT_REVIEW:
        raise ValidationError("Заказ уже обработан.")
    current = order.payment_submitted_at.isoformat() if order.payment_submitted_at else ""
    if (submitted_stamp or "") != current:
        raise ValidationError("Оплата изменилась, обновите страницу и проверьте заново.")
    fields = {}
    reference = (reference or "").strip()
    if reference and reference != order.payment_reference:
        if len(reference) > 120 or Order.objects.exclude(pk=order.pk).filter(payment_reference=reference).exists():
            raise ValidationError("Номер операции некорректен или уже использован.")
        fields["payment_reference"] = reference
    return transition(order, S.PAID, actor=actor, note="Оплата подтверждена", **fields)


@transaction.atomic
def add_note(order, actor, note):
    if not is_staff(actor):
        raise PermissionDenied
    note = str(note).strip()
    if not note:
        raise ValidationError("Пустой комментарий.")
    order = lock(order)
    _log(order, actor, "note", order.status, order.status, note)
    return order


def expire_overdue(now=None):
    now = now or timezone.now()
    count = 0
    for pk in Order.objects.filter(status=S.AWAITING_PAYMENT, expires_at__lte=now).values_list("pk", flat=True):
        try:
            transition(pk, S.EXPIRED, role="system", note="Истекло время оплаты")
            count += 1
        except ValidationError:
            pass
    return count


def _auto_fulfil(order_id):
    from . import fulfilment
    fulfilment.run_after_commit(order_id)


def _after_spend():
    try:
        from . import notify
        notify.low_balance_check()
    except Exception:  # noqa: BLE001
        pass


def _after_change(order_id, before, after):
    """Hook for notifications (bot / site). Never raises."""
    try:
        from . import notify
        notify.order_changed(order_id, before, after)
    except Exception:  # noqa: BLE001 - notifications are best effort
        import logging
        logging.getLogger(__name__).warning("Store notification failed")
