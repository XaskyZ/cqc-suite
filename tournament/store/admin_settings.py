# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
"""Admin: store settings, public toggle (superuser) and manual expiry."""
from urllib.parse import urlsplit

from django import forms
from django.contrib import messages
from django.contrib.admin.models import CHANGE, LogEntry
from django.contrib.auth import get_user_model
from django.db.models import Q
from django.contrib.contenttypes.models import ContentType
from django.shortcuts import redirect
from django.urls import path

from . import coins, services
from .access import OPERATOR_GROUP, operator_group, render_admin, store_admin_view
from .models import StoreSettings

TAB = "store_admin_settings"


def _check_url(value, host, label):
    if not value:
        return value
    try:
        p = urlsplit(value)
        ok = (p.scheme == "https" and p.hostname is not None and (p.hostname == host or p.hostname.endswith("." + host))
              and p.username is None and p.password is None and p.port in (None, 443) and value == value.strip())
    except ValueError:
        ok = False
    if not ok:
        raise forms.ValidationError(f"Укажите HTTPS-ссылку {label} без логина, пароля и стороннего порта.")
    return value


class SettingsForm(forms.ModelForm):
    coin_rate_kzt = coins.CoinsField(label="Курс: ₸ за 1 Smile Coin", required=False, max_digits=10, decimal_places=4,
                                     widget=forms.TextInput(attrs={"class": "c-input", "placeholder": "например 95.5"}))

    class Meta:
        model = StoreSettings
        fields = ["kaspi_url", "supplier_url", "coin_rate_kzt", "support_contact", "order_ttl_minutes", "notify_staff_telegram",
                  "reviews_url", "about_text", "referrals_enabled", "referral_cashback_percent", "referral_discount_percent",
                  "tiers_enabled", "tiers", "top_prizes"]
        widgets = {f: forms.TextInput(attrs={"class": "c-input"}) for f in ("kaspi_url", "supplier_url", "support_contact", "reviews_url", "tiers", "top_prizes")}
        widgets["about_text"] = forms.Textarea(attrs={"class": "c-input", "rows": 3})

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name in ("referral_cashback_percent", "referral_discount_percent", "tiers"):
            if name in self.fields:
                self.fields[name].required = False

    def _keep(self, name):
        """A field left out of the POST keeps its stored value."""
        v = self.cleaned_data.get(name)
        return getattr(self.instance, name) if v in (None, "") and name not in self.data else v

    def clean_reviews_url(self):
        v = self.cleaned_data["reviews_url"]
        if v and not v.startswith("https://"):
            raise forms.ValidationError("Нужна ссылка https://, например https://t.me/канал_отзывов")
        return v

    def clean_referral_cashback_percent(self):
        v = self._keep("referral_cashback_percent") or 0
        if v > 20:
            raise forms.ValidationError("От 0 до 20%.")
        return v

    def clean_referral_discount_percent(self):
        v = self._keep("referral_discount_percent") or 0
        if v > 30:
            raise forms.ValidationError("От 0 до 30%.")
        return v

    def clean_tiers(self):
        from .loyalty import parse_tiers
        v = (self._keep("tiers") or "").strip()
        if v and len(parse_tiers(v)) != len([x for x in v.split(",") if x.strip()]):
            raise forms.ValidationError("Формат: 10000=3,50000=5 (сумма ₸ = скидка %, скидка от 1 до 99).")
        return v

    def clean_kaspi_url(self):
        v = self.cleaned_data["kaspi_url"]
        if v and urlsplit(v).hostname != "pay.kaspi.kz":
            raise forms.ValidationError("Укажите HTTPS-ссылку pay.kaspi.kz без логина, пароля и стороннего порта.")
        return _check_url(v, "pay.kaspi.kz", "pay.kaspi.kz")

    def clean_supplier_url(self):
        return _check_url(self.cleaned_data["supplier_url"], "smile.one", "smile.one")

    def clean_coin_rate_kzt(self):
        v = self.cleaned_data["coin_rate_kzt"]
        if v is not None and v <= 0:
            raise forms.ValidationError("Курс должен быть больше 0 (или оставьте пустым).")
        return v

    def clean_order_ttl_minutes(self):
        v = self.cleaned_data["order_ttl_minutes"]
        if v is None or not 5 <= v <= 120:
            raise forms.ValidationError("От 5 до 120 минут.")
        return v


SUPER_FIELDS = ("kaspi_url", "supplier_url", "coin_rate_kzt", "order_ttl_minutes", "referrals_enabled",
                "referral_cashback_percent", "referral_discount_percent", "tiers_enabled", "tiers", "top_prizes")


def log_change(user, obj, fields):
    LogEntry.objects.create(user_id=user.pk, content_type=ContentType.objects.get_for_model(obj), object_id=str(obj.pk),
                            object_repr=str(obj)[:200], action_flag=CHANGE,
                            change_message="Магазин, изменены поля: " + ", ".join(fields))


class PublicForm(forms.Form):
    public_enabled = forms.BooleanField(required=False)
    confirm = forms.BooleanField(required=False)


@store_admin_view
def index(request):
    obj = StoreSettings.load()

    def build(data=None):
        form = SettingsForm(data, instance=obj)
        if not request.user.is_superuser:
            for name in SUPER_FIELDS:
                form.fields.pop(name)
        return form

    form = build()
    if request.method == "POST":
        form = build(request.POST)
        if form.is_valid():
            changed = list(form.changed_data)
            form.save()
            if changed:
                log_change(request.user, obj, changed)
            messages.success(request, "Настройки сохранены.")
            return redirect("store_admin_settings")
    ctx = {"form": form, "obj": obj}
    if request.user.is_superuser:
        group = operator_group()
        # superusers (full access without the group), current operators and tournament staff who may be appointed
        people = get_user_model().objects.filter(Q(is_superuser=True) | Q(groups=group) | Q(is_staff=True), is_active=True)
        ctx["staff_users"] = [{"user": u, "operator": u.groups.filter(pk=group.pk).exists()}
                              for u in people.distinct().order_by("username")]
    ctx["smileone"] = smileone_status()
    return render_admin(request, TAB, "store/admin/settings.html", ctx)


def smileone_status():
    from . import smileone
    if not smileone.has_credentials():
        return {"label": "не настроено", "css": "is-warn"}
    if not smileone.is_enabled():
        return {"label": "выключено", "css": "is-warn"}
    return {"label": "включено", "css": "is-good"}


@store_admin_view(superuser=True)
def smileone_test(request):
    from . import smileone
    if request.method == "POST":
        if not smileone.has_credentials():
            messages.error(request, "Smile One не настроен: нет SMILEONE_WEB_COOKIE (робот) или SMILEONE_UID / EMAIL / KEY (API).")
        else:
            try:
                messages.success(request, f"Smile One: подключение работает, баланс {smileone.query_points()}.")
            except smileone.SmileOneError as exc:
                messages.error(request, f"Smile One: {exc.message}")
    return redirect("store_admin_settings")


@store_admin_view(superuser=True)
def operator_toggle(request, user_id):
    if request.method == "POST":
        user = get_user_model().objects.filter(pk=user_id, is_active=True).first()
        if user and not user.is_superuser:
            group = operator_group()
            if user.groups.filter(pk=group.pk).exists():
                user.groups.remove(group)
                state = "снят"
            else:
                user.groups.add(group)
                state = "назначен"
            LogEntry.objects.create(user_id=request.user.pk, content_type=ContentType.objects.get_for_model(user), object_id=str(user.pk),
                                    object_repr=str(user)[:200], action_flag=CHANGE,
                                    change_message=f"Оператор магазина {OPERATOR_GROUP}: {state}")
            messages.success(request, f"{user.username}: оператор {state}.")
    return redirect("store_admin_settings")


@store_admin_view(superuser=True)
def public_toggle(request):
    if request.method != "POST":
        return redirect("store_admin_settings")
    form = PublicForm(request.POST)
    form.is_valid()
    if not form.cleaned_data.get("confirm"):
        messages.error(request, "Подтвердите изменение доступа галочкой.")
        return redirect("store_admin_settings")
    want = bool(form.cleaned_data.get("public_enabled"))
    obj = StoreSettings.load()
    obj.public_enabled = want
    obj.save(update_fields=["public_enabled", "updated_at"])
    log_change(request.user, obj, ["public_enabled"])
    messages.success(request, "Магазин открыт для всех." if want else "Магазин закрыт (только персонал).")
    return redirect("store_admin_settings")


@store_admin_view(superuser=True)
def expire_now(request):
    if request.method == "POST":
        messages.success(request, f"Истекло заказов: {services.expire_overdue()}.")
    return redirect("store_admin_settings")


urlpatterns = [
    path("admin/settings/", index, name="store_admin_settings"),
    path("admin/settings/public/", public_toggle, name="store_admin_settings_public"),
    path("admin/settings/operator/<int:user_id>/", operator_toggle, name="store_admin_settings_operator"),
    path("admin/settings/smileone/", smileone_test, name="store_admin_settings_smileone"),
    path("admin/settings/expire/", expire_now, name="store_admin_settings_expire"),
]
