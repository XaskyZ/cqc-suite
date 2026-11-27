# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
"""Customer orders: list, detail with timeline, cancel/repeat, saved game accounts."""
from urllib.parse import urlencode

from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect
from django.urls import NoReverseMatch, path, reverse
from django.views.decorators.http import require_POST

from . import buyer, services
from .access import render_store, store_view
from .models import Order, OrderEvent, StoreAccount, StoreSettings

S = Order.Status
ACTIVE = [S.AWAITING_PAYMENT, S.PAYMENT_REVIEW, S.PAID, S.PURCHASING]
SIDE = (S.CANCELLED, S.EXPIRED, S.REFUNDED, S.FAILED)
BADGE = {S.AWAITING_PAYMENT: "is-warn", S.PAYMENT_REVIEW: "is-info", S.PAID: "is-info", S.PURCHASING: "is-info",
         S.DELIVERED: "is-good", S.CANCELLED: "", S.EXPIRED: "", S.REFUNDED: "is-warn", S.FAILED: "is-bad"}
STEPS = [(S.AWAITING_PAYMENT, "Заказ создан"), (S.PAYMENT_REVIEW, "Оплата на проверке"), (S.PAID, "Оплачен"),
         (S.PURCHASING, "Закупается"), (S.DELIVERED, "Выдан")]
# staff notes are shown to the customer only for these target statuses (reject reason, cancel/refund reason)
SAFE_NOTE_STATUSES = {S.AWAITING_PAYMENT, S.CANCELLED, S.REFUNDED}


def _pay_url(order):
    try:
        return reverse("store_order_pay", args=[order.id])
    except NoReverseMatch:
        return f"/store/order/{order.id}/pay/"


def _msg(exc):
    return "; ".join(getattr(exc, "messages", None) or [str(exc)])


@store_view
def store_orders(request):
    flt = request.GET.get("f", "active")
    buyer.settle_user(request.user)
    qs = Order.objects.filter(user=request.user).select_related("product")
    if flt == "active":
        qs = qs.filter(status__in=ACTIVE)
    elif flt == "done":
        qs = qs.exclude(status__in=ACTIVE)
    else:
        flt = "all"
    page = Paginator(qs.order_by("-created_at"), 15).get_page(request.GET.get("page"))
    for order in page:
        order.badge = BADGE.get(order.status, "")
    filters = [("active", "Активные"), ("done", "Завершённые"), ("all", "Все")]
    return render_store(request, "store/orders.html", {"page": page, "flt": flt, "filters": filters})


def _get_order(request, order_id):
    order = get_object_or_404(Order.objects.select_related("product"), pk=order_id)
    if order.user_id != request.user.pk and not services.is_store_admin(request.user):
        raise Http404
    return order


@store_view
def store_order_detail(request, order_id):
    order = buyer.settle_expiry(_get_order(request, order_id))
    order.badge = BADGE.get(order.status, "")
    events = [e for e in order.events.all() if e.action in ("created", "status")]
    reached = {}
    for e in events:
        reached.setdefault(e.to_status, e)
    rows = []
    for status, title in STEPS:
        e = reached.get(status)
        rows.append({"title": title, "at": e.created_at if e else None, "done": e is not None,
                     "current": order.status == status})
    side_at = None
    if order.status in SIDE:
        side_at = next((e.created_at for e in reversed(events) if e.to_status == order.status), None)
    notes = [{"title": S(e.to_status).label, "at": e.created_at, "note": e.note}
             for e in events if e.action == "status" and e.note and e.to_status in SAFE_NOTE_STATUSES]
    own = order.user_id == request.user.pk
    ctx = {"order": order, "rows": rows, "side_status": order.status if order.status in SIDE else None,
           "side_at": side_at, "notes": notes, "pay_url": _pay_url(order),
           "next_step": buyer.next_step(order, StoreSettings.load()), "bonus_note": buyer.bonus_note(order.product),
           "can_pay": own and order.status == S.AWAITING_PAYMENT,
           "can_cancel": own and order.status == S.AWAITING_PAYMENT,
           "repeat_ok": own and order.product.active,
           "late_form": own and order.status == S.EXPIRED}
    return render_store(request, "store/order_detail.html", ctx)


@store_view
@require_POST
def store_order_cancel(request, order_id):
    order = _get_order(request, order_id)
    try:
        services.transition(order, S.CANCELLED, actor=request.user, role="customer", note="Отменено клиентом")
        messages.success(request, "Заказ отменён.")
    except (ValidationError, PermissionDenied) as exc:
        messages.error(request, _msg(exc))
    return redirect("store_order_detail", order_id=order.id)


@store_view
@require_POST
def store_order_late_payment(request, order_id):
    """Customer says they paid an already expired order: only a journal note, no status change."""
    order = buyer.settle_expiry(_get_order(request, order_id))
    if order.user_id != request.user.pk:
        raise PermissionDenied("Это не ваш заказ.")
    reference = request.POST.get("payment_reference", "").strip()[:120]
    if order.status != S.EXPIRED:
        messages.error(request, "Заказ не просрочен.")
    elif not reference:
        messages.error(request, "Укажите номер операции.")
    else:
        from arena import rate_limits
        ok, _ = rate_limits.consume(f"store-user-{request.user.pk}", "store-late-pay", 5, 3600)
        if not ok:
            messages.error(request, "Слишком много попыток. Попробуйте позже.")
        else:
            OrderEvent.objects.create(order=order, actor=request.user, action="late_payment_note",
                                      from_status=order.status, to_status=order.status,
                                      note=f"Клиент сообщает об оплате после истечения. Номер операции: {reference}")
            messages.success(request, "Номер записан. Оператор проверит оплату; при необходимости свяжитесь с поддержкой.")
    return redirect("store_order_detail", order_id=order.id)


@store_view
@require_POST
def store_order_repeat(request, order_id):
    order = _get_order(request, order_id)
    if not order.product.active:
        messages.error(request, "Этот пакет сейчас не продаётся. Выберите другой в каталоге.")
        return redirect("store_home")
    query = urlencode({"product": order.product.code, "game_id": order.game_id, "zone_id": order.zone_id,
                       "quantity": order.quantity})
    return redirect(f"/store/buy/?{query}")


@store_view
def store_accounts(request):
    accounts = StoreAccount.objects.filter(user=request.user)
    if request.method == "POST":
        action = request.POST.get("action")
        try:
            if action == "add":
                game_id, zone_id = services.parse_account(request.POST.get("game_id"), request.POST.get("zone_id"))
                if accounts.count() >= 20:
                    raise ValidationError("Не более 20 аккаунтов.")
                _, created = StoreAccount.objects.get_or_create(
                    user=request.user, game_id=game_id, zone_id=zone_id,
                    defaults={"label": request.POST.get("label", "").strip()[:60]})
                messages.success(request, "Аккаунт добавлен." if created else "Такой аккаунт уже сохранён.")
            elif action in ("rename", "delete"):
                account = get_object_or_404(accounts, pk=request.POST.get("id") or 0)
                if action == "rename":
                    account.label = request.POST.get("label", "").strip()[:60]
                    account.save(update_fields=["label"])
                    messages.success(request, "Название сохранено.")
                else:
                    account.delete()
                    messages.success(request, "Аккаунт удалён.")
        except ValidationError as exc:
            messages.error(request, _msg(exc))
        return redirect("store_accounts")
    return render_store(request, "store/accounts.html", {"accounts": accounts.order_by("-created_at")})


urlpatterns = [
    path("orders/", store_orders, name="store_orders"),
    path("orders/<uuid:order_id>/", store_order_detail, name="store_order_detail"),
    path("orders/<uuid:order_id>/cancel/", store_order_cancel, name="store_order_cancel"),
    path("orders/<uuid:order_id>/late-payment/", store_order_late_payment, name="store_order_late_payment"),
    path("orders/<uuid:order_id>/repeat/", store_order_repeat, name="store_order_repeat"),
    path("accounts/", store_accounts, name="store_accounts"),
]
