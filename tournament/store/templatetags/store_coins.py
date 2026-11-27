# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
"""Template filters for Smile Coins amounts (supplier side of the store)."""
from django import template

from .. import coins as coins_lib

register = template.Library()


@register.filter
def coins(value):
    """Decimal coins without trailing zeros: 500, 12.5."""
    return coins_lib.fmt(value)


@register.filter
def coins_kzt(value, coin_rate):
    """' (≈ 1234 ₸)' when the rate is set, otherwise ''."""
    kzt = coins_lib.to_kzt(value, coin_rate)
    return f" (≈ {kzt} ₸)" if kzt is not None else ""


@register.filter
def coins4(value):
    """Exchange rate (4 decimals) without trailing zeros: 95.5."""
    if value in (None, ""):
        return ""
    text = format(value, "f")
    return text.rstrip("0").rstrip(".") if "." in text else text
