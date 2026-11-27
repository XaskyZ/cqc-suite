# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
"""Admin: Smile One purchasing desk (semi-automatic: staff buy manually on the supplier site) and supplier ledger."""
from collections import OrderedDict

from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Count, Q, Sum
from django.shortcuts import get_object_or_404, redirect
from django.urls import path
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import coins, notify, services
from .access import render_admin, store_admin_view
from .models import Order, StoreSettings, SupplierLedger

S = Order.Status


def package_name(order):
    lines = order.lines()
    if len(lines) == 1:
        return lines[0][0].supplier_label or lines[0][0].display_title
    return ", ".join(f"{p.supplier_label or p.display_title} ×{q}" for p, q in lines)


def expected_cost(order):
    """Smile Coins."""
    return order.cost_coins()


def balance():
    """Smile Coins: top-ups minus purchases."""
    return SupplierLedger.objects.aggregate(s=Sum("amount_coins"))["s"] or 0


def queue_state():
    """Manual balance vs queue. Never blocks anything: only informs. Smile Coins."""
    queued = Order.objects.filter(status__in=[S.PAID, S.PURCHASING]).select_related("product")
    cost, missing = 0, 0
    for o in queued:
        c = expected_cost(o) or 0
        cost += c
        if not c:
            missing += 1
    bal = balance()
    return {"balance": bal, "queued_cost": cost, "queued_missing": missing,
            "low_balance": cost > 0 and cost > bal, "negative_balance": bal < 0}


def _card(order, now):
    minutes = int((now - (order.payment_confirmed_at or order.created_at)).total_seconds() // 60)
    order.pkg = package_name(order)
    order.pkg_full = order.pkg if len(order.lines()) > 1 else f"{order.pkg} × {order.quantity}"
    order.expected_cost = expected_cost(order)
    order.wait_minutes = max(minutes, 0)
    order.wait_hot = minutes >= 30
    return order


def _search(qs, q):
    if not q:
        return qs
    cond = Q(game_id__icontains=q) | Q(nickname__icontains=q)
    digits = "".join(ch for ch in q if ch.isdigit())
    if digits and len(digits) <= 9:
        cond |= Q(number=int(digits))
    return qs.filter(cond)


def _summary(now):
    start = now.astimezone().replace(hour=0, minute=0, second=0, microsecond=0)
    rows = {}
    for name, field in (("bought", "purchased_by__username"), ("confirmed", "payment_confirmed_by__username")):
        date_field = "purchased_at" if name == "bought" else "payment_confirmed_at"
        for r in Order.objects.filter(**{date_field + "__gte": start, field + "__isnull": False}).values(field).annotate(n=Count("pk")):
            rows.setdefault(r[field], {"name": r[field], "bought": 0, "confirmed": 0})[name] = r["n"]
    return sorted(rows.values(), key=lambda r: r["name"])


@store_admin_view
def index(request):
    now = timezone.now()
    q = request.GET.get("q", "").strip()[:60]
    base = Order.objects.select_related("product", "purchased_by")
    paid = [_card(o, now) for o in _search(base.filter(status=S.PAID), q).order_by("payment_confirmed_at", "created_at")]
    working = [_card(o, now) for o in _search(base.filter(status=S.PURCHASING), q).order_by("purchased_at", "created_at")]
    failed = [_card(o, now) for o in _search(base.filter(status=S.FAILED), q).order_by("-updated_at")]
    for o in working:
        o.refs = services.unit_refs(o)
        o.bought = len(o.refs)
        o.refs_text = ", ".join(r for r in o.refs if r)
    for o in failed:
        last = o.events.filter(action="status", to_status=S.FAILED).order_by("-created_at", "-pk").first()
        o.fail_reason = last.note if last else ""
    groups = OrderedDict()
    for o in paid:
        for product, qty in o.lines():
            g = groups.setdefault(product.pk, {"name": product.supplier_label or product.display_title, "qty": 0, "orders": 0, "diamonds": 0})
            g["qty"] += qty
            g["orders"] += 1
            g["diamonds"] += product.total_diamonds * qty
    state = queue_state()
    notify.stale_orders_alert()
    return render_admin(request, "store_admin_purchasing", "store/admin/purchasing.html", {
        "paid": paid, "working": working, "failed": failed, "groups": list(groups.values()), "q": q,
        "supplier_url": StoreSettings.load().supplier_url, "summary": _summary(now), **state,
    })


@store_admin_view
@require_POST
def step(request, order_id):
    order = get_object_or_404(Order, pk=order_id)
    action = request.POST.get("action", "")
    note = request.POST.get("note", "").strip()
    try:
        if action == "claim":
            services.transition(order, S.PURCHASING, actor=request.user)
            messages.success(request, f"{order.code} взят в работу.")
        elif action == "robot":
            from . import fulfilment
            if not fulfilment.eligible(order):
                raise ValidationError("Робот недоступен для этого заказа: проверьте, что Smile One включён, у товара есть ID и заказ не ручной.")
            result = fulfilment.auto_fulfil(order.pk)
            order.refresh_from_db()
            if result == S.DELIVERED:
                messages.success(request, f"{order.code}: робот купил и выдал. {order.supplier_reference}")
            elif result == S.FAILED:
                last = order.events.order_by("-pk").first()
                messages.error(request, f"{order.code}: робот не смог. {last.note if last else ''}")
            else:
                messages.warning(request, f"{order.code}: робот не запустился (заказ уже не в очереди).")
        elif action == "release":
            services.transition(order, S.PAID, actor=request.user, note=note)
            messages.success(request, f"{order.code} возвращён в очередь.")
        elif action == "fail":
            services.transition(order, S.FAILED, actor=request.user, note=note)
            messages.warning(request, f"{order.code} помечен как не удавшийся.")
        elif action == "unit":
            n = services.record_unit_purchase(order, request.user, request.POST.get("ref", ""))
            messages.success(request, f"{order.code}: куплено {n} из {order.quantity}.")
        elif action == "retry":
            services.transition(order, S.PURCHASING, actor=request.user, note=note)
            messages.success(request, f"{order.code} снова в работе.")
        elif action == "refund":
            services.transition(order, S.REFUNDED, actor=request.user, note=note)
            messages.warning(request, f"{order.code}: оформлен возврат (деньги вернуть вручную).")
        elif action == "deliver":
            ref = request.POST.get("supplier_reference", "").strip() or ", ".join(r for r in services.unit_refs(order) if r)
            if not ref:
                raise ValidationError("Укажите номер заказа Smile One.")
            raw = request.POST.get("supplier_cost_coins", "").strip()
            fields = {"supplier_reference": ref[:120]}
            if raw:
                fields["supplier_cost_coins"] = coins.parse_coins(raw, what="Стоимость закупки")
            services.transition(order, S.DELIVERED, actor=request.user, note=note, **fields)
            messages.success(request, f"{order.code} выдан.")
        else:
            raise ValidationError("Неизвестное действие.")
    except (ValidationError, PermissionDenied) as exc:
        messages.error(request, " ".join(getattr(exc, "messages", None) or [str(exc)]))
    return redirect("store_admin_purchasing")


@store_admin_view
def ledger(request):
    if request.method == "POST":
        kind = request.POST.get("kind", "")
        raw = request.POST.get("amount_coins", "")
        try:
            if kind not in (SupplierLedger.Kind.TOPUP, SupplierLedger.Kind.ADJUST):
                raise ValidationError("Неверный тип записи.")
            if kind == SupplierLedger.Kind.ADJUST and not request.user.is_superuser:
                raise PermissionDenied("Корректировка доступна только суперпользователю.")
            amount = coins.parse_coins(raw, allow_negative=True)
            if amount == 0 or (kind == SupplierLedger.Kind.TOPUP and amount < 0):
                raise ValidationError("Некорректная сумма.")
            note = request.POST.get("note", "").strip()[:300]
            if kind == SupplierLedger.Kind.ADJUST and not note:
                raise ValidationError("Для корректировки укажите причину.")
            SupplierLedger.objects.create(kind=kind, amount_coins=amount, note=note, actor=request.user)
            messages.success(request, "Запись добавлена.")
        except ValidationError as exc:
            messages.error(request, " ".join(exc.messages))
        return redirect("store_admin_ledger")
    kind = request.GET.get("kind", "")
    rows = SupplierLedger.objects.select_related("actor", "order")
    if kind in SupplierLedger.Kind.values:
        rows = rows.filter(kind=kind)
    state = queue_state()
    return render_admin(request, "store_admin_purchasing", "store/admin/ledger.html", {
        "rows": rows[:200], **state,
        "kind": kind, "kinds": SupplierLedger.Kind.choices, "can_adjust": request.user.is_superuser,
    })


urlpatterns = [
    path("admin/purchasing/", index, name="store_admin_purchasing"),
    path("admin/purchasing/ledger/", ledger, name="store_admin_ledger"),
    path("admin/purchasing/<uuid:order_id>/step/", step, name="store_admin_purchase_step"),
]
