# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
"""Supplier side is Smile Coins (decimal); customer side stays tenge. Coins -> tenge only via the rate."""
from decimal import Decimal
from unittest import mock

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse

from store import admin_analytics, coins, notify, services
from store.models import Order, OrderEvent, Product, StoreSettings, SupplierLedger

S = Order.Status
HINT = "укажите курс Smile Coin в настройках"


def set_rate(value):
    StoreSettings.objects.update_or_create(pk=1, defaults={"coin_rate_kzt": value})


class SmileCoinsTests(TestCase):
    def setUp(self):
        U = get_user_model()
        self.staff = U.objects.create(username="adm", is_staff=True)
        self.staff.groups.add(Group.objects.get_or_create(name="store_operator")[0])
        self.root = U.objects.create(username="root", is_staff=True, is_superuser=True); __import__("store.access", fromlist=["x"]).operator_group().user_set.add(self.root)
        self.user = U.objects.create(username="u")
        self.product = Product.objects.create(code="d86", base=78, bonus=8, price_kzt=1000, cost_coins=Decimal("12.5"), max_qty=50)
        self.client.force_login(self.staff)

    def working(self, qty=1, product=None):
        o = services.create_order(user=self.staff, product=product or self.product, quantity=qty, game_id="123", zone_id="45")
        Order.objects.filter(pk=o.pk).update(user=self.user)
        services.transition(o, S.PAID, actor=self.staff, note="Без оплаты: тест")
        return services.transition(o, S.PURCHASING, actor=self.staff)

    # parsing
    def test_parse_coins(self):
        self.assertEqual(coins.parse_coins("12,5"), Decimal("12.50"))
        self.assertEqual(coins.parse_coins(" 1 000.25 "), Decimal("1000.25"))
        self.assertEqual(coins.parse_coins("-3", allow_negative=True), Decimal("-3"))
        for bad in ("", "abc", "-1", "1.234", "1e5", "NaN", "12.5.1"):
            with self.assertRaises(ValidationError, msg=bad):
                coins.parse_coins(bad)
        self.assertEqual((coins.fmt(Decimal("500.00")), coins.fmt(Decimal("12.50")), coins.fmt(None)), ("500", "12.5", ""))
        self.assertEqual(coins.to_kzt(Decimal("12.5"), Decimal("95.5")), 1194)  # 1193.75 half up
        self.assertIsNone(coins.to_kzt(Decimal("12.5"), None))

    # delivery -> ledger
    def test_decimal_cost_on_delivery_writes_negative_coin_ledger(self):
        o = self.working()
        self.client.post(reverse("store_admin_purchase_step", args=[o.id]),
                         {"action": "deliver", "supplier_reference": "SO1", "supplier_cost_coins": "12,75"})
        o.refresh_from_db()
        self.assertEqual((o.status, o.supplier_cost_coins), (S.DELIVERED, Decimal("12.75")))
        self.assertEqual(SupplierLedger.objects.get(order=o).amount_coins, Decimal("-12.75"))
        self.assertEqual(OrderEvent.objects.filter(order=o, action="status").last().data["supplier_cost_coins"], "12.75")
        self.assertEqual(o.amount_kzt, 1000)  # customer side untouched

    def test_default_cost_is_product_coins_times_quantity(self):
        o = self.working(qty=3)
        services.transition(o, S.DELIVERED, actor=self.staff, supplier_reference="R", note="ок")
        o.refresh_from_db()
        self.assertEqual(o.supplier_cost_coins, Decimal("37.50"))
        self.assertEqual(SupplierLedger.objects.get(order=o).amount_coins, Decimal("-37.50"))

    def test_bad_cost_rejected(self):
        o = self.working()
        url = reverse("store_admin_purchase_step", args=[o.id])
        for bad in ("-5", "abc", "1.999"):
            self.client.post(url, {"action": "deliver", "supplier_reference": "SO1", "supplier_cost_coins": bad})
            o.refresh_from_db()
            self.assertEqual(o.status, S.PURCHASING, bad)
        for bad in (-1, Decimal("-0.01"), 1.5, "7", True):
            with self.assertRaises(ValidationError, msg=repr(bad)):
                services.transition(o, S.DELIVERED, actor=self.staff, supplier_reference="R", supplier_cost_coins=bad)
        self.assertFalse(SupplierLedger.objects.exists())

    def test_order_action_accepts_decimal_cost(self):
        o = self.working()
        self.client.post(reverse("store_admin_order_action", args=[o.id]),
                         {"to": "delivered", "supplier_reference": "SO-9", "supplier_cost_coins": "9.5"})
        o.refresh_from_db()
        self.assertEqual((o.status, o.supplier_cost_coins), (S.DELIVERED, Decimal("9.5")))

    # ledger
    def test_ledger_topup_accepts_comma(self):
        url = reverse("store_admin_ledger")
        self.client.post(url, {"kind": "topup", "amount_coins": "12,5"})
        self.assertEqual(SupplierLedger.objects.get().amount_coins, Decimal("12.50"))
        for bad in ("-5", "0", "abc", "", "0,001"):
            self.client.post(url, {"kind": "topup", "amount_coins": bad})
        self.assertEqual(SupplierLedger.objects.count(), 1)
        self.client.post(url, {"kind": "topup", "amount_kzt": "700"})  # the old field name is gone
        self.assertEqual(SupplierLedger.objects.count(), 1)
        resp = self.client.get(url)
        self.assertEqual(resp.context["balance"], Decimal("12.5"))
        self.assertContains(resp, "12.5 SC")
        self.assertNotContains(resp, "12.5 ₸")
        set_rate(Decimal("100"))
        self.assertContains(self.client.get(url), "(≈ 1250 ₸)")

    # catalog margin
    def test_catalog_margin_needs_rate(self):
        Product.objects.create(code="nocost", base=1, price_kzt=300, max_qty=5)
        url = reverse("store_admin_catalog")
        resp = self.client.get(url)
        row = next(p for p in resp.context["products"] if p.code == "d86")
        self.assertEqual((row.margin, row.margin_pct, row.cost_tenge, row.needs_rate), (None, None, None, True))
        self.assertContains(resp, HINT)
        self.assertContains(resp, "12.5 SC")
        set_rate(Decimal("60"))
        resp = self.client.get(url)
        rows = {p.code: p for p in resp.context["products"]}
        self.assertEqual((rows["d86"].cost_tenge, rows["d86"].margin, rows["d86"].margin_pct), (750, 250, 25))
        self.assertEqual((rows["nocost"].margin, rows["nocost"].needs_rate), (None, False))
        self.assertNotContains(resp, HINT)

    def test_product_form_cost_in_coins(self):
        url = reverse("store_admin_product_edit", args=[self.product.pk])
        base = dict(code="d86", kind="diamonds", title_ru="", title_kz="", base=78, bonus=8, price_kzt=1000, max_qty=5,
                    tag="", detail="", supplier_label="", sort=100, active="on")
        self.assertEqual(self.client.post(url, {**base, "cost_coins": "-1"}).status_code, 400)
        self.assertEqual(self.client.post(url, {**base, "cost_coins": "13,25"}).status_code, 302)
        self.product.refresh_from_db()
        self.assertEqual((self.product.cost_coins, self.product.price_kzt), (Decimal("13.25"), 1000))
        self.assertContains(self.client.get(url), "Закупка, Smile Coins")

    # analytics
    def test_analytics_with_and_without_rate(self):
        o = self.working(qty=2)
        services.transition(o, S.DELIVERED, actor=self.staff, supplier_reference="R", supplier_cost_coins=Decimal("25.5"), note="ок")
        SupplierLedger.objects.create(kind="topup", amount_coins=Decimal("100"), actor=self.staff)
        d = admin_analytics.compute("all")
        self.assertEqual((d["revenue"], d["margin"], d["margin_pct"], d["margin_orders"]), (2000, None, None, 1))
        self.assertEqual((d["cost_coins"], d["supplier_balance"]), (Decimal("25.5"), Decimal("74.5")))
        url = reverse("store_admin_analytics")
        resp = self.client.get(url, {"period": "all"})
        self.assertContains(resp, HINT)
        self.assertContains(resp, "74.5 SC")
        set_rate(Decimal("20"))
        d = admin_analytics.compute("all")
        self.assertEqual((d["margin"], d["margin_pct"]), (1490, 74))  # 2000 - 25.5 * 20
        resp = self.client.get(url, {"period": "all"})
        self.assertNotContains(resp, HINT)
        self.assertContains(resp, "1490 ₸")

    def test_refund_loss_in_coins_and_old_event_key(self):
        o = self.working()
        services.transition(o, S.DELIVERED, actor=self.staff, supplier_reference="R")
        services.transition(o, S.REFUNDED, actor=self.staff, note="возврат")
        self.assertEqual(OrderEvent.objects.get(order=o, action="refund").data["supplier_cost_coins"], "12.5")
        # an event written before the rename
        OrderEvent.objects.create(order=o, action="refund", data={"amount_kzt": 1000, "supplier_cost_kzt": 40, "after_delivery": True})
        d = admin_analytics.compute("all")
        self.assertEqual((d["refund_loss"], d["margin"]), (Decimal("52.5"), None))
        set_rate(Decimal("10"))
        self.assertEqual(admin_analytics.compute("all")["margin"], -525)

    # settings
    def test_rate_is_superuser_setting(self):
        url = reverse("store_admin_settings")
        base = {"support_contact": "", "coin_rate_kzt": "95,5"}
        self.assertNotContains(self.client.get(url), "coin_rate_kzt")
        self.client.post(url, base)  # operator: the field is not in the form
        self.assertIsNone(StoreSettings.load().coin_rate_kzt)
        self.client.force_login(self.root)
        full = {**base, "kaspi_url": "", "supplier_url": "https://www.smile.one/x", "order_ttl_minutes": 15}
        self.assertContains(self.client.get(url), "Курс: ₸ за 1 Smile Coin")
        for bad in ("0", "-2", "abc"):
            self.assertEqual(self.client.post(url, {**full, "coin_rate_kzt": bad}).status_code, 200, bad)
        self.assertEqual(self.client.post(url, full).status_code, 302)
        self.assertEqual(StoreSettings.load().coin_rate_kzt, Decimal("95.5"))
        self.assertEqual(self.client.post(url, {**full, "coin_rate_kzt": ""}).status_code, 302)
        self.assertIsNone(StoreSettings.load().coin_rate_kzt)

    # labels
    def test_units_in_ui_and_notifications(self):
        o = self.working(qty=2)
        SupplierLedger.objects.create(kind="topup", amount_coins=Decimal("10"), actor=self.staff)
        resp = self.client.get(reverse("store_admin_purchasing"))
        self.assertContains(resp, "Ручной учёт: 10 SC")
        self.assertContains(resp, 'name="supplier_cost_coins"')
        self.assertContains(resp, 'value="25"')
        self.assertContains(resp, "25 Smile Coins")  # queue vs balance warning
        client = mock.Mock()
        with mock.patch.object(notify, "_enabled", return_value=True), mock.patch.object(notify, "_staff_ids", return_value=[1]):
            self.assertTrue(notify.low_balance_check(client=client))
        text = client.call.call_args.kwargs["text"]
        self.assertIn("10 Smile Coins", text)
        self.assertNotIn("₸", text)
        services.transition(o, S.DELIVERED, actor=self.staff, supplier_reference="R", note="ок")
        detail = self.client.get(reverse("store_admin_order", args=[o.id]))
        self.assertContains(detail, "себестоимость 25 Smile Coins")
        csv_text = self.client.get(reverse("store_admin_orders"), {"export": "csv"}).content.decode("utf-8")
        self.assertIn("Себестоимость, Smile Coins", csv_text)
