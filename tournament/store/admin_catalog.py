# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
"""Admin: catalog of products."""
from django import forms
from django.contrib import messages
from django.contrib.admin.models import CHANGE, LogEntry
from django.contrib.contenttypes.models import ContentType
from django.db.models import Count, ProtectedError, Q
from django.shortcuts import get_object_or_404, redirect
from django.urls import path
from django.views.decorators.http import require_POST

from . import coins
from .access import store_admin_view, render_admin
from .models import OrderItem, Product

TAB = "store_admin_catalog"


class ProductForm(forms.ModelForm):
    cost_coins = coins.CoinsField(label="Закупка, Smile Coins", required=False, min_value=0, max_digits=12, decimal_places=2,
                                  help_text="Цена пакета на Smile One в Smile Coins, можно дробную: 12.5")

    class Meta:
        model = Product
        fields = ["code", "kind", "title_ru", "title_kz", "base", "bonus", "price_kzt", "cost_coins", "max_qty",
                  "tag", "detail", "supplier_label", "supplier_product_id", "active", "sort"]
        widgets = {"detail": forms.Textarea(attrs={"class": "c-textarea", "rows": 3})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for f in self.fields.values():
            if not isinstance(f.widget, (forms.CheckboxInput, forms.Textarea)):
                f.widget.attrs.setdefault("class", "c-input")
        self.locked = bool(self.instance.pk and self.instance.orders.exists())
        if self.locked:
            for name in ("code", "kind"):
                self.fields[name].disabled = True
                self.fields[name].help_text = "Есть заказы - менять нельзя."

    def clean_price_kzt(self):
        v = self.cleaned_data["price_kzt"]
        if not v or v <= 0:
            raise forms.ValidationError("Цена должна быть больше 0.")
        return v

    def clean_max_qty(self):
        v = self.cleaned_data["max_qty"]
        if not 1 <= v <= 50:
            raise forms.ValidationError("От 1 до 50.")
        return v


@store_admin_view(superuser=True)
def smileone_products(request):
    from . import smileone
    rows, error = [], ""
    if not smileone.is_configured():
        error = "Smile One API выключен или не настроен."
    else:
        try:
            rows = smileone.product_list()
        except smileone.SmileOneError as exc:
            error = exc.message
    return render_admin(request, TAB, "store/admin/smileone_products.html", {"rows": rows, "error": error})


def _margin(p, rate):
    """-> (cost in tenge, margin in tenge, margin %). All None when the cost or the coin rate is unknown."""
    cost_tenge = coins.to_kzt(p.cost_coins, rate)
    if cost_tenge is None:
        return None, None, None
    m = p.price_kzt - cost_tenge
    return cost_tenge, m, round(m * 100 / p.price_kzt) if p.price_kzt else None


@store_admin_view
def catalog(request):
    qs = Product.objects.annotate(orders_count=Count("orders"))
    kind = request.GET.get("kind", "")
    state = request.GET.get("state", "")
    q = request.GET.get("q", "").strip()
    if kind in Product.Kind.values:
        qs = qs.filter(kind=kind)
    if state == "active":
        qs = qs.filter(active=True)
    elif state == "inactive":
        qs = qs.filter(active=False)
    if q:
        qs = qs.filter(Q(code__icontains=q) | Q(title_ru__icontains=q))
    rows = []
    rate = coins.rate()
    for p in qs.order_by("sort", "price_kzt", "pk"):
        p.cost_tenge, p.margin, p.margin_pct = _margin(p, rate)
        p.needs_rate = p.cost_coins is not None and rate is None
        rows.append(p)
    return render_admin(request, TAB, "store/admin/catalog.html", {
        "products": rows, "kinds": Product.Kind.choices, "f_kind": kind, "f_state": state, "f_q": q,
        "rate_hint": coins.RATE_HINT})


def _in_use(p):
    return p.orders.exists() or OrderItem.objects.filter(product=p).exists()


IN_USE_TEXT = "Товар есть в заказах — снимите его с продажи (галочка «Продаётся»)."


def _save_form(request, instance, title):
    old_price = instance.price_kzt if instance and instance.pk else None  # the form mutates the instance on validation
    form = ProductForm(request.POST or None, instance=instance)
    if request.method == "POST" and form.is_valid():
        saved = form.save()
        if old_price is not None and old_price != saved.price_kzt:
            LogEntry.objects.create(user_id=request.user.pk, content_type=ContentType.objects.get_for_model(Product),
                                    object_id=str(saved.pk), object_repr=str(saved)[:200], action_flag=CHANGE,
                                    change_message=f"Цена: {old_price} → {saved.price_kzt} ₸")
        messages.success(request, "Товар сохранён.")
        return redirect("store_admin_catalog")
    can_delete = bool(instance and instance.pk and request.user.is_superuser and not _in_use(instance))
    return render_admin(request, TAB, "store/admin/product_form.html", {
        "form": form, "product": instance, "form_title": title, "can_delete": can_delete},
        status=400 if request.method == "POST" else 200)


@store_admin_view
def product_new(request):
    return _save_form(request, None, "Новый товар")


@store_admin_view
def product_edit(request, pk):
    p = get_object_or_404(Product, pk=pk)
    return _save_form(request, p, f"Товар: {p.display_title}")


@store_admin_view(superuser=True)
@require_POST
def product_delete(request, pk):
    p = get_object_or_404(Product, pk=pk)
    if _in_use(p):
        messages.error(request, IN_USE_TEXT)
        return redirect("store_admin_product_edit", pk=pk)
    try:
        p.delete()
    except ProtectedError:
        messages.error(request, IN_USE_TEXT)
        return redirect("store_admin_product_edit", pk=pk)
    messages.success(request, "Товар удалён.")
    return redirect("store_admin_catalog")


def scale_price(price, pct):
    """Whole tenge, half up."""
    return max(1, (price * (100 + pct) + 50) // 100)


@store_admin_view
@require_POST
def bulk(request):
    ids = [int(i) for i in request.POST.getlist("ids") if i.isdigit()]
    products = list(Product.objects.filter(pk__in=ids))
    action = request.POST.get("action", "")
    if not products:
        messages.error(request, "Ничего не выбрано.")
        return redirect("store_admin_catalog")
    if action in ("activate", "deactivate"):
        Product.objects.filter(pk__in=ids).update(active=action == "activate")
        messages.success(request, f"Обновлено товаров: {len(products)}.")
    elif action == "toggle":
        p = products[0]
        Product.objects.filter(pk=p.pk).update(active=not p.active)
    elif action == "sort":
        try:
            val = int(request.POST.get("sort", ""))
            if val < 0:
                raise ValueError
        except ValueError:
            messages.error(request, "Порядок - целое число от 0.")
            return redirect("store_admin_catalog")
        Product.objects.filter(pk__in=ids).update(sort=val)
        messages.success(request, f"Порядок задан: {len(products)}.")
    elif action == "percent":
        try:
            pct = int(request.POST.get("pct", ""))
            if not -90 <= pct <= 500:
                raise ValueError
        except ValueError:
            messages.error(request, "Процент - целое число от -90 до 500.")
            return redirect("store_admin_catalog")
        if request.POST.get("confirm") != "1":
            preview = [(p, p.price_kzt, scale_price(p.price_kzt, pct)) for p in products]
            return render_admin(request, TAB, "store/admin/catalog.html", {
                "preview": preview, "pct": pct, "ids": ids, "products": []})
        for p in products:
            Product.objects.filter(pk=p.pk).update(price_kzt=scale_price(p.price_kzt, pct))
        messages.success(request, f"Цены изменены на {pct}%: {len(products)}.")
    else:
        messages.error(request, "Неизвестное действие.")
    return redirect("store_admin_catalog")


urlpatterns = [
    path("admin/catalog/", catalog, name="store_admin_catalog"),
    path("admin/catalog/smileone/", smileone_products, name="store_admin_smileone_products"),
    path("admin/catalog/new/", product_new, name="store_admin_product_new"),
    path("admin/catalog/bulk/", bulk, name="store_admin_catalog_bulk"),
    path("admin/catalog/<int:pk>/", product_edit, name="store_admin_product_edit"),
    path("admin/catalog/<int:pk>/delete/", product_delete, name="store_admin_product_delete"),
]
