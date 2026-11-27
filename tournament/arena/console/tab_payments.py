# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
"""Console tab 'payments' — read/organize view; decisions go through review_payment."""
import csv
from datetime import datetime, timedelta

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db.models import Count, Q, Sum
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect
from django.urls import path
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from .. import services
from ..models import Outbox, Payment
from .common import console_view, render_tab

SORTS = {
    "new": ("-submitted_at", "-pk"),
    "old": ("submitted_at", "pk"),
    "team": ("participant__team__name", "pk"),
    "status": ("status", "pk"),
}
FEE = 2200


def _date(value, end=False):
    try:
        day = datetime.strptime(value, "%Y-%m-%d")
    except (TypeError, ValueError):
        return None
    if end:
        day += timedelta(days=1)
    return timezone.make_aware(day)


def filtered(request):
    qs = Payment.objects.select_related("participant", "participant__team").all()
    g = request.GET
    status = g.get("status", "")
    if status in Payment.Status.values:
        qs = qs.filter(status=status)
    team = g.get("team", "").strip()
    if team:
        qs = qs.filter(participant__team__name__icontains=team)
    q = g.get("q", "").strip()
    if q:
        qs = qs.filter(Q(participant__nickname__icontains=q) | Q(bank_reference__icontains=q))
    start, end = _date(g.get("from")), _date(g.get("to"), True)
    if start:
        qs = qs.filter(submitted_at__gte=start)
    if end:
        qs = qs.filter(submitted_at__lt=end)
    sort = g.get("sort", "new")
    sort = sort if sort in SORTS else "new"
    return qs.order_by(*SORTS[sort]), {"status": status, "team": team, "q": q, "from": g.get("from", ""), "to": g.get("to", ""), "sort": sort}


def aging(payment, now=None):
    if payment.status != Payment.Status.REVIEW or not payment.submitted_at:
        return ""
    wait = (now or timezone.now()) - payment.submitted_at
    if wait > timedelta(hours=2):
        return "bad"
    if wait > timedelta(minutes=30):
        return "warn"
    return ""


@console_view
def index(request):
    qs, f = filtered(request)
    now = timezone.now()
    page = Paginator(qs, 25).get_page(request.GET.get("page"))
    for p in page.object_list:
        p.aging = aging(p, now)
    base = Payment.objects.all()
    counts = {row["status"]: row["n"] for row in base.values("status").annotate(n=Count("pk"))}
    statuses = [{"value": v, "label": l, "count": counts.get(v, 0)} for v, l in Payment.Status.choices]
    confirmed_sum = base.filter(status=Payment.Status.CONFIRMED).aggregate(s=Sum("amount"))["s"] or 0
    expected = base.filter(required=True, participant__active=True).aggregate(s=Sum("amount"))["s"] or 0
    query = request.GET.copy()
    query.pop("page", None)
    return render_tab(request, "payments", "arena/console/payments.html", {
        "page": page, "f": f, "statuses": statuses, "status_choices": Payment.Status.choices,
        "confirmed_sum": confirmed_sum, "expected": expected, "outstanding": max(expected - confirmed_sum, 0),
        "querystring": query.urlencode(), "review_count": counts.get(Payment.Status.REVIEW, 0), "next": request.get_full_path(),
    })


def _back(request):
    target = request.POST.get("next", "")
    if target.startswith("/console/payments/") and url_has_allowed_host_and_scheme(target, allowed_hosts={request.get_host()}):
        return redirect(target)
    return redirect("console_payments")


@require_POST
@console_view
def approve(request, payment_id):
    """One click: the organizer has seen the transfer in Kaspi; no operation number is asked."""
    payment = get_object_or_404(Payment.objects.select_related("participant__team"), pk=payment_id)
    team = payment.participant.team
    try:
        services.review_payment(payment.pk, True, actor_user=request.user)
        admitted = services.admit_if_ready(team, request.user)
        messages.success(request, f"Взнос игрока {payment.participant.nickname} подтверждён."
                         + (f" Команда {team.name} допущена к турниру." if admitted else ""))
    except ValidationError as exc:
        for text in exc.messages:
            messages.error(request, text)
    return _back(request)


@require_POST
@console_view
def approve_all(request):
    confirmed, admitted = services.approve_all_in_review(request.user)
    if confirmed or admitted:
        messages.success(request, f"Подтверждено взносов: {confirmed}."
                         + (" Допущены команды: " + ", ".join(admitted) + "." if admitted else ""))
    else:
        messages.info(request, "На проверке нет взносов.")
    return _back(request)


def _safe(value):
    text = "" if value is None else str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


@console_view
def export(request):
    qs, _ = filtered(request)
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = 'attachment; filename="payments.csv"'
    response.write("﻿")
    writer = csv.writer(response)
    writer.writerow(["Код", "Игрок", "Команда", "Сумма", "Статус", "Банковская операция", "Отправлена", "Проверена"])
    for p in qs:
        writer.writerow([_safe(x) for x in (
            p.code, p.participant.nickname, p.participant.team.name, p.amount, p.get_status_display(),
            p.bank_reference or "", p.submitted_at.isoformat() if p.submitted_at else "",
            p.reviewed_at.isoformat() if p.reviewed_at else "")])
    return response


@console_view
def detail(request, payment_id):
    payment = get_object_or_404(Payment.objects.select_related("participant", "participant__team", "reviewed_by"), pk=payment_id)
    return render_tab(request, "payments", "arena/console/payments.html", {
        "payment": payment, "audits": payment.audits.select_related("actor_user"),
        "notifications": Outbox.objects.filter(payment=payment), "aging": aging(payment),
    })


urlpatterns = [
    path("", index, name="console_payments"),
    path("export/", export, name="console_payments_export"),
    path("approve-all/", approve_all, name="console_payments_approve_all"),
    path("<int:payment_id>/approve/", approve, name="console_payments_approve"),
    path("<int:payment_id>/", detail, name="console_payments_detail"),
]
