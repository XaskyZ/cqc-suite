# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
"""Admin: payments queue (orders in review), decisions, history of decisions, CSV export."""
import csv
from datetime import timedelta

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Count, Sum
from django.http import HttpResponse
from django.shortcuts import redirect
from django.urls import path
from django.utils import timezone
from django.views.decorators.http import require_POST

from .access import render_admin, store_admin_view
from .models import Order, OrderEvent
from . import notify, services
from .services import confirm_payment, lock, transition

S = Order.Status


def _age(order, now):
    minutes = int((now - (order.payment_submitted_at or order.updated_at)).total_seconds() // 60)
    if minutes >= 60:
        return minutes, "bad", "более часа"
    if minutes >= 10:
        return minutes, "warn", "более 10 мин"
    return minutes, "info", "новая"


def safe_cell(value):
    """Neutralize spreadsheet formulas in CSV cells."""
    text = str(value if value is not None else "")
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


def kpis(now=None):
    now = now or timezone.now()
    review = Order.objects.filter(status=S.PAYMENT_REVIEW).aggregate(n=Count("pk"), s=Sum("amount_kzt"))
    start_today = now.astimezone().replace(hour=0, minute=0, second=0, microsecond=0)

    def confirmed(since):
        return Order.objects.exclude(channel=Order.Channel.ADMIN).exclude(status=S.REFUNDED).filter(payment_confirmed_at__gte=since).aggregate(s=Sum("amount_kzt"))["s"] or 0

    return {"review_count": review["n"] or 0, "review_sum": review["s"] or 0, "today": confirmed(start_today),
            "d7": confirmed(now - timedelta(days=7)), "d30": confirmed(now - timedelta(days=30))}


def _history(request):
    result = request.GET.get("result", "")
    q = request.GET.get("q", "").strip()
    events = OrderEvent.objects.filter(action="status", from_status=S.PAYMENT_REVIEW,
                                       to_status__in=[S.PAID, S.AWAITING_PAYMENT])
    if result == "paid":
        events = events.filter(to_status=S.PAID)
    elif result == "rejected":
        events = events.filter(to_status=S.AWAITING_PAYMENT)
    if q:
        digits = "".join(ch for ch in q if ch.isdigit())
        if digits:
            events = events.filter(order__number=int(digits))
        else:
            events = events.filter(actor__username__icontains=q)
    for key, lookup in (("from", "created_at__date__gte"), ("to", "created_at__date__lte")):
        if request.GET.get(key):
            try:
                events = events.filter(**{lookup: request.GET[key]})
            except (ValidationError, ValueError):
                pass
    return events.select_related("order", "actor").order_by("-created_at", "-pk"), result, q


@store_admin_view
def index(request):
    now = timezone.now()
    events, result, q = _history(request)
    if request.GET.get("export") == "csv":
        response = HttpResponse(content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = 'attachment; filename="store-payments.csv"'
        response.write("﻿")
        writer = csv.writer(response)
        writer.writerow([safe_cell(c) for c in ["Время", "Заказ", "Сумма, ₸", "Решение", "Администратор", "Причина"]])
        for e in events[:5000]:
            writer.writerow([safe_cell(c) for c in [e.created_at.isoformat(), e.order.code, e.order.amount_kzt,
                             "подтверждена" if e.to_status == S.PAID else "отклонена",
                             e.actor.get_username() if e.actor else "", e.note]])
        return response
    queue = []
    for order in Order.objects.filter(status=S.PAYMENT_REVIEW).select_related("product", "user").order_by("payment_submitted_at", "created_at"):
        minutes, tone, label = _age(order, now)
        queue.append({"order": order, "minutes": minutes, "tone": tone, "label": label, "window": notify.pay_window(order),
                      "same": services.same_amount_orders(order),
                      "stamp": order.payment_submitted_at.isoformat() if order.payment_submitted_at else ""})
    query = request.GET.copy()
    query.pop("export", None)
    return render_admin(request, "store_admin_payments", "store/admin/payments.html", {
        "queue": queue, "kpi": kpis(now), "history": events[:200], "result": result, "q": q,
        "date_from": request.GET.get("from", ""), "date_to": request.GET.get("to", ""),
        "query": query.urlencode(),
    })


@store_admin_view
@require_POST
def decide(request, order_id):
    decision = request.POST.get("decision", "")
    stamp = request.POST.get("submitted_at", "")
    reason = request.POST.get("reason", "").strip()
    reference = request.POST.get("payment_reference", "").strip()
    try:
        with transaction.atomic():
            order = lock(order_id)
            if decision == "approve":
                confirm_payment(order, request.user, stamp, reference)
                messages.success(request, f"{order.code}: оплата подтверждена.")
            elif decision == "reject":
                if order.status != S.PAYMENT_REVIEW:
                    raise ValidationError("Заказ уже обработан.")
                current = order.payment_submitted_at.isoformat() if order.payment_submitted_at else ""
                if stamp != current:
                    raise ValidationError("Оплата изменилась, обновите страницу и проверьте заново.")
                if not reason:
                    raise ValidationError("Укажите причину отклонения.")
                transition(order, S.AWAITING_PAYMENT, actor=request.user, note=reason)
                messages.success(request, f"{order.code}: оплата отклонена.")
            else:
                raise ValidationError("Неизвестное решение.")
    except ValidationError as exc:
        messages.error(request, " ".join(exc.messages))
    return redirect("store_admin_payments")


urlpatterns = [
    path("admin/payments/", index, name="store_admin_payments"),
    path("admin/payments/<uuid:order_id>/decide/", decide, name="store_admin_payment_decide"),
]
