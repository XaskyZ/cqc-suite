# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
"""Admin: global order journal with filters and CSV export."""
import csv
from datetime import datetime, time, timedelta
from urllib.parse import urlencode

from django.core.paginator import Paginator
from django.http import HttpResponse
from django.urls import path
from django.utils import timezone

from .access import render_admin, store_admin_view
from .models import Order, OrderEvent

TAB = "store_admin_journal"


def _date(value):
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return None


def _cell(value):
    text = "" if value is None else str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


def filtered(params):
    qs = OrderEvent.objects.select_related("order", "actor").order_by("-created_at", "-pk")
    action = (params.get("action") or "").strip()
    actor = (params.get("actor") or "").strip()
    to_status = (params.get("to_status") or "").strip()
    code = (params.get("code") or "").strip()
    if action:
        qs = qs.filter(action=action)
    if actor:
        qs = qs.filter(actor__username__icontains=actor)
    if to_status:
        qs = qs.filter(to_status=to_status)
    if code:
        digits = "".join(ch for ch in code if ch.isdigit())
        qs = qs.filter(order__number=int(digits)) if digits else qs.none()
    d_from, d_to = _date(params.get("date_from")), _date(params.get("date_to"))
    tz = timezone.get_current_timezone()
    if d_from:
        qs = qs.filter(created_at__gte=timezone.make_aware(datetime.combine(d_from, time.min), tz))
    if d_to:
        qs = qs.filter(created_at__lt=timezone.make_aware(datetime.combine(d_to + timedelta(days=1), time.min), tz))
    return qs, {"action": action, "actor": actor, "to_status": to_status, "code": code,
                "date_from": params.get("date_from") or "", "date_to": params.get("date_to") or ""}


@store_admin_view
def index(request):
    qs, f = filtered(request.GET)
    query = urlencode({k: v for k, v in f.items() if v})
    if request.GET.get("export") == "csv":
        response = HttpResponse(content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = 'attachment; filename="store-journal.csv"'
        response.write("﻿")
        w = csv.writer(response, delimiter=";")
        w.writerow(["Время", "Заказ", "Действие", "Из", "В", "Кто", "Заметка"])
        for e in qs[:20000]:
            w.writerow([_cell(v) for v in (e.created_at.strftime("%Y-%m-%d %H:%M:%S"), e.order.code, e.action,
                                           e.from_status, e.to_status, e.actor.username if e.actor_id else "", e.note)])
        return response
    page = Paginator(qs, 50).get_page(request.GET.get("page"))
    actions = sorted(OrderEvent.objects.order_by().values_list("action", flat=True).distinct())
    return render_admin(request, TAB, "store/admin/journal.html", {
        "page": page, "f": f, "query": query, "actions": actions, "statuses": Order.Status.choices})


urlpatterns = [path("admin/journal/", index, name="store_admin_journal")]
