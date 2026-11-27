# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
"""CQC Store (MLBB top-up). Closed preview: visible to staff only while StoreSettings.public_enabled is False.

Purchasing from the supplier (Smile One) is semi-automatic: staff open the supplier page from the
purchasing desk, buy manually, then record the supplier reference and mark delivery.

Units: customer prices and order amounts (`*_kzt`) are tenge. The supplier side (`*_coins`: product
purchase cost, order supplier cost, balance ledger) is Smile Coins - the shop's Smile One account is the
Brazilian one. Coins turn into tenge only through StoreSettings.coin_rate_kzt (see store/coins.py).
"""
import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models


class StoreSettings(models.Model):
    public_enabled = models.BooleanField("Магазин открыт для всех", default=False)
    kaspi_url = models.URLField("Ссылка Kaspi Pay для оплаты", blank=True)
    support_contact = models.CharField("Контакт поддержки", max_length=200, blank=True)
    order_ttl_minutes = models.PositiveIntegerField("Время на оплату, мин", default=15)
    supplier_url = models.URLField("Страница закупки (Smile One)", default="https://www.smile.one/ru/merchant/mobilelegends")
    delivery_eta_text = models.CharField("Срок выдачи (текст)", max_length=120, default="обычно 5–30 минут в рабочее время")
    refund_policy = models.TextField("Условия возврата", blank=True)
    notify_staff_telegram = models.BooleanField("Уведомлять админов в Telegram", default=True)
    coin_rate_kzt = models.DecimalField("Курс: ₸ за 1 Smile Coin", max_digits=10, decimal_places=4, null=True, blank=True)
    reviews_url = models.URLField("Ссылка на отзывы", blank=True)
    about_text = models.TextField("О магазине (для бота)", blank=True)
    referrals_enabled = models.BooleanField("Реферальная программа", default=True)
    referral_cashback_percent = models.PositiveSmallIntegerField("Кешбэк пригласившему, %", default=1)
    referral_discount_percent = models.PositiveSmallIntegerField("Разовая скидка другу и пригласившему, %", default=3)
    tiers_enabled = models.BooleanField("Скидки за сумму покупок за месяц", default=True)
    tiers = models.CharField("Пороги: сумма ₸=скидка %", max_length=200, default="10000=3,50000=5,100000=7,250000=10",
                             help_text="Через запятую. За каждый порог в месяце — одна разовая скидка.")
    top_prizes = models.CharField("Призы топа месяца: место=₸", max_length=200, blank=True,
                                  help_text="Например 1=20000,2=10000,3=5000. Пусто — призы не показываются. Начисляются вручную на кошелёк.")
    updated_at = models.DateTimeField(auto_now=True)

    @classmethod
    def load(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj

    def __str__(self):
        return "Настройки магазина"


class Product(models.Model):
    class Kind(models.TextChoices):
        DIAMONDS = "diamonds", "Алмазы"
        BONUS = "bonus", "Двойные алмазы"
        PASS = "passes", "Пропуски"

    code = models.SlugField("Код", max_length=40, unique=True)
    kind = models.CharField("Тип", max_length=10, choices=Kind.choices, default=Kind.DIAMONDS)
    title_ru = models.CharField("Название (RU)", max_length=120, blank=True)
    title_kz = models.CharField("Название (KZ)", max_length=120, blank=True)
    base = models.PositiveIntegerField("Алмазы", default=0)
    bonus = models.PositiveIntegerField("Бонус", default=0)
    price_kzt = models.PositiveIntegerField("Цена, ₸")
    cost_coins = models.DecimalField("Закупка, Smile Coins", max_digits=12, decimal_places=2, null=True, blank=True,
                                     validators=[MinValueValidator(0)])
    max_qty = models.PositiveIntegerField("Макс. в заказе", default=5)
    tag = models.CharField("Метка", max_length=40, blank=True)
    detail = models.TextField("Описание", blank=True)
    supplier_label = models.CharField("Пакет на Smile One", max_length=120, blank=True,
                                      help_text="Как пакет называется на странице поставщика: что нажать при закупке.")
    supplier_product_id = models.CharField("ID товара Smile One (API)", max_length=60, blank=True,
                                           help_text="Для автозакупки через API. Пусто - только ручная закупка.")
    active = models.BooleanField("Продаётся", default=True)
    sort = models.PositiveIntegerField("Порядок", default=100)

    class Meta:
        ordering = ["sort", "price_kzt", "pk"]

    @property
    def total_diamonds(self):
        return self.base + self.bonus

    @property
    def display_title(self):
        if self.title_ru:
            return self.title_ru
        return f"{self.total_diamonds} алмазов" if self.kind != self.Kind.PASS else self.code

    def __str__(self):
        return self.display_title


class StoreAccount(models.Model):
    """A saved MLBB account of a customer."""
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="store_accounts")
    game_id = models.CharField(max_length=30)
    zone_id = models.CharField(max_length=10)
    nickname = models.CharField(max_length=100, blank=True)
    label = models.CharField(max_length=60, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "game_id", "zone_id"], name="store_account_unique")]


class Order(models.Model):
    class Status(models.TextChoices):
        AWAITING_PAYMENT = "awaiting", "Ожидает оплаты"
        PAYMENT_REVIEW = "review", "Оплата на проверке"
        PAID = "paid", "Оплачен, ждёт закупки"
        PURCHASING = "purchasing", "Закупается"
        DELIVERED = "delivered", "Выдан"
        CANCELLED = "cancelled", "Отменён"
        EXPIRED = "expired", "Истёк"
        REFUNDED = "refunded", "Возврат"
        FAILED = "failed", "Ошибка выдачи"

    class Channel(models.TextChoices):
        WEB = "web", "Сайт"
        MINIAPP = "miniapp", "Mini App"
        BOT = "bot", "Бот"
        ADMIN = "admin", "Вручную (админ)"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    number = models.PositiveIntegerField(unique=True, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="store_orders")
    channel = models.CharField(max_length=10, choices=Channel.choices, default=Channel.WEB)
    product = models.ForeignKey(Product, on_delete=models.PROTECT, related_name="orders")
    quantity = models.PositiveIntegerField(default=1)
    unit_price_kzt = models.PositiveIntegerField()
    amount_kzt = models.PositiveIntegerField()  # to pay via Kaspi, after discount and wallet
    discount_kzt = models.PositiveIntegerField(default=0)
    wallet_kzt = models.PositiveIntegerField(default=0)
    game_id = models.CharField(max_length=30)
    zone_id = models.CharField(max_length=10)
    nickname = models.CharField(max_length=100, blank=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.AWAITING_PAYMENT, db_index=True)
    client_token = models.CharField(max_length=64, blank=True)
    payment_reference = models.CharField(max_length=120, blank=True)
    payment_submitted_at = models.DateTimeField(null=True, blank=True)
    payment_confirmed_at = models.DateTimeField(null=True, blank=True)
    payment_confirmed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    supplier_reference = models.CharField(max_length=120, blank=True)
    supplier_cost_coins = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True,
                                              validators=[MinValueValidator(0)])
    purchased_at = models.DateTimeField(null=True, blank=True)
    purchased_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    delivered_at = models.DateTimeField(null=True, blank=True)
    delivered_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    manual = models.BooleanField("Ручная выдача", default=False)
    staff_note = models.TextField(blank=True, max_length=2000)
    customer_note = models.TextField(blank=True, max_length=500)
    expires_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [models.UniqueConstraint(fields=["payment_reference"], condition=~models.Q(payment_reference=""), name="store_unique_payment_reference"),
                       models.UniqueConstraint(fields=["user", "client_token"], condition=~models.Q(client_token=""), name="store_unique_client_token")]

    @property
    def code(self):
        return f"CQC-{self.number:05d}"

    def lines(self):
        """[(product, qty)] - cart items when present (multi-package orders), else the single product."""
        items = getattr(self, "_lines", None)
        if items is None:
            items = [(i.product, i.quantity) for i in self.items.select_related("product").all()] if self.pk else []
            if not items:
                items = [(self.product, self.quantity)]
            self._lines = items
        return items

    @property
    def summary(self):
        return ", ".join(f"{p.display_title} ×{q}" for p, q in self.lines())

    @property
    def subtotal(self):
        return self.amount_kzt + self.discount_kzt + self.wallet_kzt

    def cost_coins(self):
        """Expected Smile Coins for the whole order; None when any package has no purchase cost."""
        total = 0
        for product, qty in self.lines():
            if product.cost_coins is None:
                return None
            total += product.cost_coins * qty
        return total

    def __str__(self):
        return self.code


class OrderItem(models.Model):
    """One package line of a cart order. Order.product/quantity keep the first line / total units."""
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="items")
    product = models.ForeignKey(Product, on_delete=models.PROTECT, related_name="+")
    quantity = models.PositiveIntegerField()
    unit_price_kzt = models.PositiveIntegerField()

    class Meta:
        ordering = ["pk"]


class StoreProfile(models.Model):
    """Shop-side preferences of a buyer: language, who invited them."""
    class Lang(models.TextChoices):
        RU = "ru", "Русский"
        KK = "kk", "Қазақша"

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="store_profile")
    lang = models.CharField(max_length=2, choices=Lang.choices, default=Lang.RU)
    referred_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    hide_in_top = models.BooleanField("Скрывать ник в рейтинге", default=False)
    created_at = models.DateTimeField(auto_now_add=True)


class WalletEntryQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise ValidationError("Журнал кошелька нельзя изменять.")

    def delete(self):
        raise ValidationError("Журнал кошелька нельзя удалять.")


class WalletEntry(models.Model):
    """Append-only buyer wallet (tenge). Balance = sum of amounts. Spend-only credit: no cash-out."""
    class Kind(models.TextChoices):
        CASHBACK = "cashback", "Кешбэк за реферала"
        PRIZE = "prize", "Приз"
        SPEND = "spend", "Оплата заказа"
        RETURN = "return", "Возврат на кошелёк"
        ADJUST = "adjust", "Корректировка"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="wallet_entries")
    kind = models.CharField(max_length=10, choices=Kind.choices)
    amount_kzt = models.IntegerField()
    order = models.ForeignKey(Order, on_delete=models.PROTECT, null=True, blank=True, related_name="wallet_entries")
    note = models.CharField(max_length=300, blank=True)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    objects = WalletEntryQuerySet.as_manager()

    class Meta:
        ordering = ["-created_at", "-pk"]


class Coupon(models.Model):
    """One-time percent discount. Taken by an order on creation; released if that order is cancelled/expires."""
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="store_coupons")
    percent = models.PositiveSmallIntegerField()
    source = models.CharField(max_length=40)  # ref_welcome / ref_bonus:<user id> / tier:YYYY-MM:<threshold>
    order = models.ForeignKey(Order, on_delete=models.SET_NULL, null=True, blank=True, related_name="coupons")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-percent", "created_at"]
        constraints = [models.UniqueConstraint(fields=["user", "source"], name="store_coupon_once")]


class OrderEventQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise ValidationError("Журнал заказа нельзя изменять.")

    def delete(self):
        raise ValidationError("Журнал заказа нельзя удалять.")


class OrderEvent(models.Model):
    """Append-only order history."""
    order = models.ForeignKey(Order, on_delete=models.PROTECT, related_name="events")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    action = models.CharField(max_length=40)
    from_status = models.CharField(max_length=12, blank=True)
    to_status = models.CharField(max_length=12, blank=True)
    note = models.TextField(blank=True, max_length=2000)
    data = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    objects = OrderEventQuerySet.as_manager()

    class Meta:
        ordering = ["created_at", "pk"]


class SupplierLedger(models.Model):
    """Manual Smile One balance ledger: top-ups (+) and spends (-) in Smile Coins."""
    class Kind(models.TextChoices):
        TOPUP = "topup", "Пополнение"
        SPEND = "spend", "Закупка"
        ADJUST = "adjust", "Корректировка"

    kind = models.CharField(max_length=8, choices=Kind.choices)
    amount_coins = models.DecimalField(max_digits=12, decimal_places=2)
    order = models.ForeignKey(Order, on_delete=models.PROTECT, null=True, blank=True, related_name="ledger")
    note = models.CharField(max_length=300, blank=True)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-pk"]
