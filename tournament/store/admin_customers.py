# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
"""Admin: customers (users with orders or saved accounts)."""
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Max, Q, Sum
from django.http import Http404
from django.shortcuts import redirect
from django.urls import path
from django.views.decorators.http import require_POST

from . import loyalty

from .access import render_admin, store_admin_view
from .models import Order, OrderEvent, StoreAccount, WalletEntry

TAB = "store_admin_customers"


def _tg(user):
    ident = getattr(user, "telegram_identity", None) if user else None
    if ident is None:
        return ""
    return f"@{ident.username}" if ident.username else str(ident.telegram_id)


@store_admin_view
def index(request):
    User = get_user_model()
    q = (request.GET.get("q") or "").strip()
    base = User.objects.filter(Q(store_orders__isnull=False) | Q(store_accounts__isnull=False)).values("pk")
    qs = (User.objects.filter(pk__in=base)
          .select_related("telegram_identity")
          .annotate(
              orders_count=Count("store_orders", distinct=True),
              delivered_sum=Sum("store_orders__amount_kzt", filter=Q(store_orders__status=Order.Status.DELIVERED)),
              last_order=Max("store_orders__created_at"),
              accounts_count=Count("store_accounts", distinct=True))
          .order_by("-last_order", "username"))
    if q:
        qs = qs.filter(Q(username__icontains=q) | Q(telegram_identity__username__icontains=q.lstrip("@")))
    page = Paginator(qs, 50).get_page(request.GET.get("page"))
    rows = [{"user": u, "tg": _tg(u)} for u in page.object_list]
    return render_admin(request, TAB, "store/admin/customers.html", {"rows": rows, "page": page, "q": q})


@store_admin_view
def detail(request, user_id):
    user = get_user_model().objects.select_related("telegram_identity").filter(pk=user_id).first()
    if user is None:
        raise Http404
    orders = list(Order.objects.filter(user=user).select_related("product").order_by("-created_at"))
    if not orders and not StoreAccount.objects.filter(user=user).exists():
        raise Http404
    ltv = sum(o.amount_kzt for o in orders if o.status == Order.Status.DELIVERED)
    notes = OrderEvent.objects.filter(order__user=user).exclude(note="").select_related("order", "actor").order_by("-created_at")[:50]
    return render_admin(request, TAB, "store/admin/customer.html", {
        "customer": user, "tg": _tg(user), "orders": orders, "ltv": ltv,
        "accounts": StoreAccount.objects.filter(user=user).order_by("-created_at"), "notes": notes,
        "wallet": loyalty.balance(user), "wallet_entries": WalletEntry.objects.filter(user=user).select_related("order", "actor")[:30],
        "coupons": loyalty.coupons(user), "kinds": [(WalletEntry.Kind.ADJUST, "Корректировка"), (WalletEntry.Kind.PRIZE, "Приз")]})


@store_admin_view
@require_POST
def wallet_adjust(request, user_id):
    """Superuser: credit a prize or correct the buyer wallet. Append-only, the reason is required."""
    if not request.user.is_superuser:
        raise PermissionDenied
    user = get_user_model().objects.filter(pk=user_id).first()
    if user is None:
        raise Http404
    try:
        amount = int(request.POST.get("amount", ""))
    except ValueError:
        amount = 0
    if request.POST.get("direction") == "debit":
        amount = -abs(amount)
    elif request.POST.get("direction") == "credit":
        amount = abs(amount)
    note = (request.POST.get("note") or "").strip()
    kind = request.POST.get("kind") if request.POST.get("kind") in (WalletEntry.Kind.PRIZE, WalletEntry.Kind.ADJUST) else WalletEntry.Kind.ADJUST
    if not amount or abs(amount) > 1_000_000 or not note:
        messages.error(request, "Укажите сумму (не 0, до 1 000 000 ₸) и причину.")
    else:
        with transaction.atomic():
            loyalty.profile(user, lock=True)  # serialises wallet changes of this buyer
            ok = loyalty.balance(user) + amount >= 0
            if ok:
                loyalty.credit(user, amount, kind, note=note, actor=request.user)
        if ok:
            messages.success(request, f"Кошелёк: {'+' if amount > 0 else ''}{amount} ₸.")
        else:
            messages.error(request, "Баланс не может стать отрицательным.")
    return redirect("store_admin_customer", user_id=user.pk)


urlpatterns = [
    path("admin/customers/", index, name="store_admin_customers"),
    path("admin/customers/<int:user_id>/", detail, name="store_admin_customer"),
    path("admin/customers/<int:user_id>/wallet/", wallet_adjust, name="store_admin_customer_wallet"),
]
