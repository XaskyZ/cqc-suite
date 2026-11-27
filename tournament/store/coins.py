# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
"""Smile Coins: the unit of everything on the supplier side.

The shop's Smile One account is the Brazilian one and its balance is kept in Smile Coins, so product
purchase cost, per-order supplier cost and the balance ledger are coins (2 decimals). Customer prices
and order amounts are tenge. Coins become tenge only through StoreSettings.coin_rate_kzt; when the rate
is not set there is no tenge equivalent and no profit figure (never subtract coins from tenge).
"""
import re
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from django import forms
from django.core.exceptions import ValidationError

UNIT = "Smile Coins"
SHORT = "SC"
RATE_HINT = "укажите курс Smile Coin в настройках"
CENT = Decimal("0.01")
_number = re.compile(r"^-?\d{1,10}(?:\.\d{1,2})?$")


def _clean(raw):
    return str(raw if raw is not None else "").strip().replace(" ", "").replace("\xa0", "").replace(",", ".")


def parse_coins(raw, *, allow_negative=False, what="Сумма"):
    """Text from a form ('12.5', '12,5', '1 000') -> Decimal with 2 places. Raises ValidationError."""
    text = _clean(raw)
    if not _number.match(text):
        raise ValidationError(f"{what}: укажите число в {UNIT}, например 12.5 (не больше двух знаков после запятой).")
    value = Decimal(text).quantize(CENT)
    if value < 0 and not allow_negative:
        raise ValidationError(f"{what} не может быть отрицательной.")
    return value


def to_coins(value, what="Стоимость закупки"):
    """Value passed by code (int or Decimal) -> non-negative Decimal with 2 places. Raises ValidationError."""
    if isinstance(value, bool) or not isinstance(value, (int, Decimal)):
        raise ValidationError(f"{what} должна быть числом в {UNIT}.")
    try:
        result = Decimal(value).quantize(CENT, rounding=ROUND_HALF_UP)
    except InvalidOperation:
        raise ValidationError(f"{what} должна быть числом в {UNIT}.") from None
    if not result.is_finite() or result < 0 or result >= Decimal(10) ** 10:
        raise ValidationError(f"{what} должна быть числом в {UNIT} (не меньше 0).")
    return result


def fmt(value):
    """Decimal -> '500' / '12.5' / '12.34' (no trailing zeros); '' for None."""
    if value is None or value == "":
        return ""
    try:
        text = format(Decimal(str(value)).quantize(CENT, rounding=ROUND_HALF_UP), "f")
    except InvalidOperation:
        return str(value)
    return text.rstrip("0").rstrip(".") if "." in text else text


def rate():
    """Tenge per 1 Smile Coin, or None when the owner has not set it."""
    from .models import StoreSettings
    value = StoreSettings.load().coin_rate_kzt
    return value if value and value > 0 else None


def to_kzt(amount, coin_rate):
    """Coins -> whole tenge (half up); None when there is no rate or no amount."""
    if amount is None or not coin_rate:
        return None
    return int((Decimal(str(amount)) * Decimal(str(coin_rate))).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def event_cost(data):
    """Supplier cost stored in an OrderEvent.data; old events used the key `supplier_cost_kzt`."""
    raw = (data or {}).get("supplier_cost_coins")
    if raw is None:
        raw = (data or {}).get("supplier_cost_kzt")
    try:
        return Decimal(str(raw or 0))
    except InvalidOperation:
        return Decimal(0)


class CoinsField(forms.DecimalField):
    """Decimal form field that also accepts a comma as the decimal separator."""
    widget = forms.TextInput

    def to_python(self, value):
        if isinstance(value, str):
            value = _clean(value)
        return super().to_python(value)

    def widget_attrs(self, widget):
        attrs = super().widget_attrs(widget)
        attrs.setdefault("inputmode", "decimal")
        return attrs
