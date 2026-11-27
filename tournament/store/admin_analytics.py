# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
"""Admin: analytics (revenue = delivered orders). Charts are pure HTML/CSS bars using c-w-NN classes.

Revenue is tenge, supplier cost is Smile Coins: margin exists only when the coin rate is set.
"""
from datetime import timedelta
from decimal import Decimal

from django.db.models import Count, Sum
from django.urls import path
from django.utils import timezone

from . import coins
from .access import render_admin, store_admin_view
from .models import Order, OrderEvent, SupplierLedger

S = Order.Status
PERIODS = [("today", "Сегодня"), ("7d", "7 дней"), ("30d", "30 дней"), ("all", "Всё время")]


def bar(value, top):
    """Nearest 10% width class suffix."""
    return int(round((value / top) * 10)) * 10 if top else 0


def _start(period, now):
    midnight = now.astimezone().replace(hour=0, minute=0, second=0, microsecond=0)
    return {"today": midnight, "7d": now - timedelta(days=7), "30d": now - timedelta(days=30)}.get(period)


def _bars(rows, key="value"):
    top = max([r[key] for r in rows] or [0])
    for r in rows:
        r["w"] = bar(r[key], top)
    return rows


def compute(period, now=None):
    now = now or timezone.now()
    start = _start(period, now)
    created = Order.objects.all()
    delivered = Order.objects.filter(status=S.DELIVERED)
    if start:
        created = created.filter(created_at__gte=start)
        delivered = delivered.filter(delivered_at__gte=start)
    agg = delivered.aggregate(rev=Sum("amount_kzt"), n=Count("pk"))
    revenue, n_del = agg["rev"] or 0, agg["n"] or 0
    labels = dict(Order.Status.choices)
    by_status = {r["status"]: r["n"] for r in created.values("status").annotate(n=Count("pk"))}
    status_rows = _bars([{"label": labels[k], "value": v} for k, v in by_status.items()])
    n_created = created.count()
    n_paid = created.filter(payment_confirmed_at__isnull=False).count()
    n_delivered = created.filter(delivered_at__isnull=False).count()
    funnel = _bars([{"label": "Создано", "value": n_created}, {"label": "Оплачено", "value": n_paid},
                    {"label": "Выдано", "value": n_delivered}])
    for r in funnel:
        r["pct"] = round(r["value"] * 100 / n_created) if n_created else 0
    products = _bars([{"label": str(r["product__code"]), "value": r["qty"] or 0, "amount": r["rev"] or 0}
                      for r in delivered.values("product__code").annotate(qty=Sum("quantity"), rev=Sum("amount_kzt")).order_by("-qty")[:8]])
    channel_labels = dict(Order.Channel.choices)
    channels = _bars([{"label": channel_labels.get(r["channel"], r["channel"]), "value": r["rev"] or 0}
                      for r in delivered.values("channel").annotate(rev=Sum("amount_kzt")).order_by("-rev")])
    known = delivered.filter(supplier_cost_coins__isnull=False)
    k = known.aggregate(rev=Sum("amount_kzt"), cost=Sum("supplier_cost_coins"), n=Count("pk"))
    refunds = OrderEvent.objects.filter(action="refund")
    if start:
        refunds = refunds.filter(created_at__gte=start)
    refunded_amount, loss = 0, Decimal(0)  # tenge returned to customers / Smile Coins already spent
    for e in refunds:
        refunded_amount += int(e.data.get("amount_kzt") or 0)
        if e.data.get("after_delivery"):
            loss += coins.event_cost(e.data)
    rate = coins.rate()
    cost_coins = k["cost"] or Decimal(0)
    if rate is None:  # coins cannot be subtracted from tenge without the rate
        margin = margin_pct = None
    else:
        margin = (k["rev"] or 0) - coins.to_kzt(cost_coins + loss, rate)
        margin_pct = round(margin * 100 / k["rev"]) if k["rev"] else None
    spans = [(o.delivered_at - o.payment_confirmed_at).total_seconds() for o in delivered.filter(payment_confirmed_at__isnull=False)]
    avg_minutes = round(sum(spans) / len(spans) / 60, 1) if spans else None
    today = timezone.localdate()
    days = [today - timedelta(days=i) for i in range(13, -1, -1)]
    totals = dict.fromkeys(days, 0)
    for o in Order.objects.filter(status=S.DELIVERED, delivered_at__gte=timezone.now() - timedelta(days=15)):
        d = timezone.localtime(o.delivered_at).date()
        if d in totals:
            totals[d] += o.amount_kzt
    daily = _bars([{"label": d.strftime("%d.%m"), "value": v} for d, v in totals.items()])
    return {
        "revenue": revenue, "delivered_count": n_del, "avg_check": round(revenue / n_del) if n_del else 0,
        "status_rows": status_rows, "funnel": funnel, "products": products, "channels": channels,
        "margin": margin, "margin_pct": margin_pct, "margin_orders": k["n"] or 0, "margin_hint": coins.RATE_HINT,
        "cost_coins": cost_coins, "refunded_amount": refunded_amount, "refund_loss": loss,
        "supplier_balance": SupplierLedger.objects.aggregate(s=Sum("amount_coins"))["s"] or 0,
        "avg_minutes": avg_minutes, "daily": daily,
    }


@store_admin_view
def index(request):
    period = request.GET.get("period", "30d")
    if period not in dict(PERIODS):
        period = "30d"
    ctx = compute(period)
    ctx.update(period=period, periods=PERIODS)
    return render_admin(request, "store_admin_analytics", "store/admin/analytics.html", ctx)


urlpatterns = [path("admin/analytics/", index, name="store_admin_analytics")]
