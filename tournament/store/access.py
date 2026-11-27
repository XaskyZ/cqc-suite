# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
"""Access guards + render helpers for the store. Closed preview: staff only unless StoreSettings.public_enabled."""
from functools import wraps

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import render

from .models import StoreSettings
from .services import can_access_store, is_staff

# (url name, title) for the store admin tab bar
ADMIN_TABS = [
    ("store_admin_orders", "Заказы"),
    ("store_admin_purchasing", "Закупка Smile One"),
    ("store_admin_catalog", "Каталог"),
    ("store_admin_payments", "Оплаты"),
    ("store_admin_analytics", "Аналитика"),
    ("store_admin_customers", "Клиенты"),
    ("store_admin_journal", "Журнал"),
    ("store_admin_settings", "Настройки"),
]


OPERATOR_GROUP = "store_operator"


def is_store_operator(user):
    """May use /store/admin/: the store_operator group or a superuser. The tournament is_staff flag does not count."""
    from .services import is_store_admin
    return is_store_admin(user)


def operator_group():
    from django.contrib.auth.models import Group
    return Group.objects.get_or_create(name=OPERATOR_GROUP)[0]


def store_view(func):
    """Customer-facing store page. While closed, only staff pass."""
    @wraps(func)
    @login_required
    def wrapped(request, *args, **kwargs):
        if not can_access_store(request.user):
            raise PermissionDenied("Магазин пока закрыт.")
        return func(request, *args, **kwargs)
    return wrapped


def store_admin_view(func=None, *, superuser=False):
    def decorate(view):
        @wraps(view)
        @login_required
        def wrapped(request, *args, **kwargs):
            if not is_store_operator(request.user):
                raise PermissionDenied("Управление магазином доступно только операторам магазина.")
            if superuser and not request.user.is_superuser:
                raise PermissionDenied("Это действие магазина доступно только суперпользователю.")
            return view(request, *args, **kwargs)
        return wrapped
    return decorate(func) if func else decorate


def render_store(request, template, context=None, status=200):
    ctx = {"store_team": is_store_operator(request.user), "store_settings": StoreSettings.load(), "store_closed_preview": not StoreSettings.load().public_enabled}
    ctx.update(context or {})
    return render(request, template, ctx, status=status)


def render_admin(request, tab, template, context=None, status=200):
    tabs = [{"name": name, "title": title, "active": name == tab} for name, title in ADMIN_TABS]
    title = next((t for n, t in ADMIN_TABS if n == tab), "Магазин")
    from django.db.models import Sum
    from .models import SupplierLedger
    balance = SupplierLedger.objects.aggregate(v=Sum("amount_coins"))["v"] or 0  # Smile Coins
    from . import coins, smileone
    api_balance, api_error = smileone.cached_balance()
    ctx = {"store_tabs": tabs, "store_tab_title": title, "store_balance": balance, "coin_rate": coins.rate(),
           "smileone_balance": api_balance, "smileone_error": api_error, "smileone_on": smileone.is_configured()}
    ctx.update(context or {})
    return render_store(request, template, ctx, status=status)
