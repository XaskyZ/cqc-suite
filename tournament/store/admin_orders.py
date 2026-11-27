# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
"""Admin: orders list, detail, actions, notes, manual issue (ручная выдача). All changes go through services."""
import csv
from datetime import datetime, timedelta

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect
from django.urls import path
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import coins, services
from .access import render_admin, store_admin_view
from .models import Order, Product, StoreSettings

S = Order.Status
TAB = "store_admin_orders"
SORTS = {"new": "-created_at", "old": "created_at", "amount": "-amount_kzt", "amount_asc": "amount_kzt"}
SORT_LABELS = [("new", "Сначала новые"), ("old", "Сначала старые"), ("amount", "Сумма по убыванию"), ("amount_asc", "Сумма по возрастанию")]
# target status: (label, danger, reason required, payment ref, supplier ref, cost, main, heading)
ACTION_META = {
    S.PAYMENT_REVIEW: ("Отметить: оплата на проверке", False, False, True, False, False, True, "Оплата на проверке"),
    S.AWAITING_PAYMENT: ("Отклонить оплату", True, True, False, False, False, False, "Отклонить оплату"),
    S.PAID: ("Подтвердить оплату", False, False, True, False, False, True, "Подтвердить оплату"),
    S.PURCHASING: ("В закупку", False, False, False, True, False, True, "Передать в закупку"),
    S.DELIVERED: ("Отметить выданным", False, False, False, True, True, True, "Отметить выданным"),
    S.CANCELLED: ("Отменить", True, True, False, False, False, False, "Отменить заказ"),
    S.EXPIRED: ("Пометить истёкшим", True, False, False, False, False, False, "Пометить истёкшим"),
    S.REFUNDED: ("Возврат", True, True, False, False, False, False, "Возврат денег"),
    S.FAILED: ("Ошибка выдачи", True, True, False, False, False, False, "Сообщить об ошибке выдачи"),
}


def _parse_date(value, end=False):
    try:
        day = datetime.strptime(value, "%Y-%m-%d")
    except (TypeError, ValueError):
        return None
    if end:
        day += timedelta(days=1)
    return timezone.make_aware(day)


def _filtered(request):
    qs = Order.objects.select_related("product", "user")
    g = request.GET
    statuses = [s for s in g.getlist("status") if s in Order.Status.values]
    if statuses:
        qs = qs.filter(status__in=statuses)
    if g.get("channel") in Order.Channel.values:
        qs = qs.filter(channel=g["channel"])
    if g.get("product", "").isdigit():
        qs = qs.filter(product_id=int(g["product"]))
    start, end = _parse_date(g.get("date_from")), _parse_date(g.get("date_to"), end=True)
    if start:
        qs = qs.filter(created_at__gte=start)
    if end:
        qs = qs.filter(created_at__lt=end)
    q = g.get("q", "").strip()
    if q:
        cond = Q(game_id__icontains=q) | Q(nickname__icontains=q) | Q(payment_reference__icontains=q) | Q(supplier_reference__icontains=q)
        digits = q.upper().replace("CQC-", "").strip()
        if digits.isdigit():
            cond |= Q(number=int(digits))
        qs = qs.filter(cond)
    sort = g.get("sort") if g.get("sort") in SORTS else "new"
    return qs.order_by(SORTS[sort], "-pk"), statuses, sort


def _safe(value):
    text = "" if value is None else str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


def _csv(qs):
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = 'attachment; filename="store-orders.csv"'
    response.write("﻿")
    w = csv.writer(response)
    w.writerow(["Код", "Создан", "Статус", "Канал", "Пакет", "Кол-во", "Сумма ₸", "Game ID", "Zone", "Ник", "Клиент",
                "Оплата", "Закупка", "Себестоимость, Smile Coins", "Ручной"])
    for o in qs.iterator():
        w.writerow([_safe(x) for x in (
            o.code, timezone.localtime(o.created_at).strftime("%Y-%m-%d %H:%M"), o.get_status_display(), o.get_channel_display(),
            o.summary, o.quantity, o.amount_kzt, o.game_id, o.zone_id, o.nickname, o.user.username if o.user else "",
            o.payment_reference, o.supplier_reference, coins.fmt(o.supplier_cost_coins),
            "да" if o.manual else "")])
    return response


@store_admin_view
def orders(request):
    qs, statuses, sort = _filtered(request)
    if request.GET.get("export") == "csv":
        return _csv(qs)
    counts = {row["status"]: row["n"] for row in Order.objects.values("status").annotate(n=Count("pk"))}
    kpis = [{"value": s.value, "label": s.label, "count": counts.get(s.value, 0)} for s in Order.Status]
    page = Paginator(qs, 30).get_page(request.GET.get("page"))
    params = request.GET.copy()
    params.pop("page", None)
    params.pop("export", None)
    export = params.copy()
    export["export"] = "csv"
    return render_admin(request, TAB, "store/admin/orders.html", {
        "page": page, "kpis": kpis, "statuses": statuses, "sort": sort, "sorts": SORT_LABELS,
        "channels": Order.Channel.choices, "products": Product.objects.all(), "f": request.GET,
        "qs": params.urlencode(), "export_qs": export.urlencode(), "status_choices": Order.Status.choices,
    })


def _actions(order):
    result = []
    for (before, to), roles in services.ALLOWED.items():
        if before != order.status or "staff" not in roles:
            continue
        label, danger, reason, pay, sup, cost, main, heading = ACTION_META[to]
        if (before, to) == (S.PURCHASING, S.PAID):
            label, reason, main, heading = "Вернуть в очередь", True, False, "Вернуть в очередь"
        unpaid = to == S.PAID and before in (S.AWAITING_PAYMENT, S.EXPIRED)
        result.append({"to": to.value, "label": label, "danger": danger, "reason": reason, "pay": pay, "sup": sup, "cost": cost,
                       "main": main, "heading": heading, "unpaid": unpaid})
    return result


@store_admin_view
def order_detail(request, order_id):
    order = get_object_or_404(Order.objects.select_related("product", "user", "payment_confirmed_by", "purchased_by", "delivered_by"), pk=order_id)
    return render_admin(request, TAB, "store/admin/order_detail.html", {
        "order": order, "events": order.events.select_related("actor"), "actions": _actions(order),
        "supplier_url": StoreSettings.load().supplier_url,
    })


@store_admin_view
@require_POST
def order_action(request, order_id):
    order = get_object_or_404(Order, pk=order_id)
    p = request.POST
    to = p.get("to", "")
    fields = {}
    if p.get("payment_reference", "").strip():
        fields["payment_reference"] = p["payment_reference"].strip()
    if p.get("supplier_reference", "").strip():
        fields["supplier_reference"] = p["supplier_reference"].strip()
    cost = p.get("supplier_cost_coins", "").strip()
    try:
        if to not in Order.Status.values:
            raise ValidationError("Неизвестный статус.")
        if cost:
            fields["supplier_cost_coins"] = coins.parse_coins(cost, what="Стоимость закупки")
        note_text = p.get("note", "").strip()
        unpaid_reason = p.get("unpaid_reason", "").strip()
        if unpaid_reason and not fields.get("payment_reference") and not note_text.startswith("Без оплаты:"):
            note_text = f"Без оплаты: {unpaid_reason}"
        if to == S.PAID and order.status in (S.AWAITING_PAYMENT, S.EXPIRED) and not fields.get("payment_reference"):
            if not note_text.startswith("Без оплаты:"):
                raise ValidationError("Укажите номер операции Kaspi или причину «Без оплаты».")
            if not note_text.removeprefix("Без оплаты:").strip():
                raise ValidationError("Укажите причину после «Без оплаты:».")
        services.transition(order, to, actor=request.user, role="staff", note=note_text, **fields)
        messages.success(request, f"{order.code}: статус изменён.")
    except ValidationError as exc:
        messages.error(request, " ".join(exc.messages))
    except PermissionDenied as exc:
        messages.error(request, str(exc) or "Недостаточно прав для этого действия.")
    return redirect("store_admin_order", order_id=order.pk)


@store_admin_view
@require_POST
def order_note(request, order_id):
    order = get_object_or_404(Order, pk=order_id)
    try:
        services.add_note(order, request.user, request.POST.get("note", ""))
        messages.success(request, "Комментарий добавлен.")
    except ValidationError as exc:
        messages.error(request, " ".join(exc.messages))
    return redirect("store_admin_order", order_id=order.pk)


def _notify_superusers(order, actor, reason):
    """Best effort: tell superusers about every admin-channel order."""
    try:
        from arena.models import TelegramIdentity
        from arena.telegram import TelegramClient
        client = TelegramClient()
        text = f"Ручной заказ {order.code} ({order.get_status_display()}) создал {actor.username}. Причина: {reason}"
        for ident in TelegramIdentity.objects.filter(user__is_superuser=True, user__is_active=True):
            client.call("sendMessage", chat_id=ident.telegram_id, text=text)
    except Exception:  # noqa: BLE001 - notification must never break the order
        pass


@store_admin_view
def manual(request):
    ctx = {"is_super": request.user.is_superuser, "products": Product.objects.filter(active=True), "f": request.POST if request.method == "POST" else {}}
    if request.method == "POST":
        p = request.POST
        try:
            reason = p.get("reason", "").strip()
            if not reason:
                raise ValidationError("Укажите причину (приз, компенсация и т.п.).")
            if not p.get("product", "").isdigit() or not p.get("quantity", "").isdigit():
                raise ValidationError("Выберите пакет и количество.")
            product = Product.objects.filter(pk=int(p["product"])).first()
            if not product:
                raise ValidationError("Пакет не найден.")
            user = None
            username = p.get("username", "").strip()
            if username:
                user = get_user_model().objects.filter(username__iexact=username).first()
                if not user:
                    raise ValidationError(f"Пользователь «{username}» не найден.")
            issued = bool(p.get("already_issued"))
            unpaid = bool(p.get("no_payment")) or issued
            if issued and not request.user.is_superuser:
                raise PermissionDenied("«Уже выдано» доступно только суперпользователю.")
            sup_ref = p.get("supplier_reference", "").strip()
            cost_raw = p.get("supplier_cost_coins", "").strip()
            issue_cost = coins.parse_coins(cost_raw, what="Себестоимость") if cost_raw else 0
            with transaction.atomic():
                order = services.create_order(user=user, product=product, quantity=int(p["quantity"]), game_id=p.get("game_id", ""),
                                              zone_id=p.get("zone_id", ""), nickname=p.get("nickname", ""), channel=Order.Channel.ADMIN,
                                              actor=request.user, note=reason)
                if unpaid:
                    services.transition(order, S.PAID, actor=request.user, role="staff", note=f"Без оплаты: {reason}")
                if issued:
                    fields = {"supplier_reference": sup_ref} if sup_ref else {}
                    fields["supplier_cost_coins"] = issue_cost
                    services.transition(order, S.DELIVERED, actor=request.user, role="staff",
                                        note=p.get("issue_note", "").strip() or f"Ручная выдача: {reason}", **fields)
            _notify_superusers(order, request.user, reason)
            messages.success(request, f"Создан заказ {order.code}.")
            return redirect("store_admin_order", order_id=order.pk)
        except (ValidationError, PermissionDenied) as exc:
            messages.error(request, " ".join(exc.messages) if hasattr(exc, "messages") else str(exc))
    return render_admin(request, TAB, "store/admin/manual.html", ctx)


urlpatterns = [
    path("admin/orders/", orders, name="store_admin_orders"),
    path("admin/orders/manual/", manual, name="store_admin_manual"),
    path("admin/orders/<uuid:order_id>/", order_detail, name="store_admin_order"),
    path("admin/orders/<uuid:order_id>/action/", order_action, name="store_admin_order_action"),
    path("admin/orders/<uuid:order_id>/note/", order_note, name="store_admin_order_note"),
]
