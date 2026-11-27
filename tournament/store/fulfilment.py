# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
"""Automatic purchase on Smile One right after payment confirmation (manual desk stays as the fallback).

Runs synchronously via transaction.on_commit. Idempotency: PAID->PURCHASING happens exactly once (row lock),
each unit is marked with an `unit_attempt` event BEFORE the supplier call and `bought_unit` after it. If an
attempt has no result (timeout / garbled reply) we stop and mark FAILED instead of retrying blindly.
"""
import logging

from django.core.exceptions import ValidationError

from . import services, smileone
from .models import Order, OrderEvent

logger = logging.getLogger(__name__)
S = Order.Status
MAX_UNITS = 5
CHECK_NOTE = "проверьте в кабинете Smile One"


def eligible(order):
    return (smileone.is_configured() and bool(order.product.supplier_product_id) and not order.manual
            and order.channel != Order.Channel.ADMIN and 1 <= order.quantity <= MAX_UNITS
            and len(order.lines()) == 1)  # cart orders with several packages are bought by hand


def verify_account(product, game_id, zone_id):
    """Nickname via Smile One getrole. '' when not configured or supplier unreachable (fail open);
    raises ValidationError when the supplier says the account does not exist."""
    if not smileone.is_configured():
        return ""
    try:
        return smileone.get_role(game_id, zone_id, product.supplier_product_id or None)
    except smileone.SmileOneError as exc:
        if exc.kind == "api":
            raise ValidationError("Аккаунт не найден, проверьте ID и Zone ID") from None
        return ""


def _fail(order, reason):
    try:
        services.transition(order.pk, S.FAILED, role="system", note=reason[:1900])
    except Exception:  # noqa: BLE001
        logger.error("auto fulfilment: cannot mark %s failed", order.pk, exc_info=True)


def auto_fulfil(order_id):
    """Returns the final status, or None when skipped (order stays PAID for the manual desk)."""
    order = Order.objects.select_related("product").filter(pk=order_id).first()
    if not order or order.status != S.PAID or not eligible(order):
        return None
    try:
        order = services.transition(order, S.PURCHASING, role="system", note="Автозакупка Smile One")
    except ValidationError:
        return None  # someone else took it
    done = services.units_bought(order)
    if OrderEvent.objects.filter(order=order, action="unit_attempt").count() > done:
        _fail(order, f"Результат прошлой попытки неизвестен: {CHECK_NOTE}")
        return S.FAILED
    for index in range(done, order.quantity):
        services._log(order, None, "unit_attempt", order.status, order.status, f"Попытка {index + 1} из {order.quantity}")
        try:
            ref = smileone.create_order(order.game_id, order.zone_id, order.product.supplier_product_id,
                                        expected_coins=order.product.cost_coins)
        except smileone.SmileOneError as exc:
            if exc.outcome_unknown:
                _fail(order, f"Неизвестен результат закупки {index + 1} из {order.quantity} ({exc.message}): {CHECK_NOTE}")
            else:
                _fail(order, f"Smile One отклонил закупку {index + 1} из {order.quantity}: {exc.message}")
            return S.FAILED
        except Exception:  # noqa: BLE001 - never retry blindly
            logger.error("auto fulfilment crashed for %s", order.pk, exc_info=True)
            _fail(order, f"Сбой при закупке {index + 1} из {order.quantity}: {CHECK_NOTE}")
            return S.FAILED
        services._log(order, None, "bought_unit", order.status, order.status, f"Куплено {index + 1} из {order.quantity}",
                      {"ref": ref, "auto": True})
    refs = ", ".join(r for r in services.unit_refs(order) if r)
    cost = order.product.cost_coins  # Smile Coins per unit
    try:
        services.transition(order.pk, S.DELIVERED, role="system", note="Автовыдача Smile One", supplier_reference=refs[:120],
                            supplier_cost_coins=(cost * order.quantity) if cost is not None else 0)
    except Exception:  # noqa: BLE001
        logger.error("auto fulfilment: delivery step failed for %s", order.pk, exc_info=True)
        _fail(order, f"Закуплено, но не удалось закрыть заказ: {CHECK_NOTE}")
        return S.FAILED
    return S.DELIVERED


def run_after_commit(order_id):
    """on_commit hook: never raises. Runs only when the owner switched fully automatic purchase on."""
    from django.conf import settings
    if not settings.SMILEONE_AUTO:
        return
    try:
        auto_fulfil(order_id)
    except Exception:  # noqa: BLE001
        logger.error("auto fulfilment hook failed", exc_info=True)
