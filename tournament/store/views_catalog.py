# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
"""Storefront catalog: active products, filter by kind and search (works without JS)."""
from django.urls import path

from . import buyer
from .access import store_view, render_store
from .models import Product

KINDS = [("diamonds", "Алмазы"), ("bonus", "Двойные алмазы"), ("passes", "Пропуски")]


@store_view
def index(request):
    kinds = {k for k, _ in KINDS}
    kind = request.GET.get("kind", "")
    if kind not in kinds:
        kind = ""
    q = request.GET.get("q", "").strip()[:60]
    all_products = list(Product.objects.filter(active=True))
    products = [p for p in all_products if (not kind or p.kind == kind)
                and (not q or q.lower() in f"{p.display_title} {p.total_diamonds} {p.tag} {p.price_kzt}".lower())]
    tabs = [{"key": k, "title": t, "active": k == kind} for k, t in [("", "Все")] + KINDS]
    return render_store(request, "store/catalog.html", {
        "products": products, "tabs": tabs, "kind": kind, "q": q, "has_products": bool(all_products),
        "bonus_note": buyer.BONUS_NOTE})


urlpatterns = [path("", index, name="store_home")]
