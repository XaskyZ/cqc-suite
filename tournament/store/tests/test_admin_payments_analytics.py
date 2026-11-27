# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from store import services
from store.admin_analytics import compute
from store.admin_payments import kpis
from store.models import Order, OrderEvent, Product, StoreSettings, SupplierLedger

S = Order.Status


class Base(TestCase):
    def setUp(self):
        U = get_user_model()
        self.staff = U.objects.create(username="admin", is_staff=True)
        self.staff.groups.add(__import__("django.contrib.auth.models", fromlist=["Group"]).Group.objects.get_or_create(name="store_operator")[0])
        self.plain = U.objects.create(username="plain")
        self.product = Product.objects.create(code="d86", base=78, bonus=8, price_kzt=500, max_qty=5)

    def review(self, ref, qty=1):
        o = services.create_order(user=self.staff, product=self.product, quantity=qty, game_id="5", zone_id="6")
        services.transition(o, S.PAYMENT_REVIEW, actor=self.staff, role="customer", payment_reference=ref)
        Order.objects.filter(pk=o.pk).update(user=None)
        return Order.objects.get(pk=o.pk)

    def decide(self, o, **data):
        data.setdefault("submitted_at", o.payment_submitted_at.isoformat())
        self.client.force_login(self.staff)
        return self.client.post(reverse("store_admin_payment_decide", args=[o.id]), data)


class PaymentsTests(Base):
    def test_approve_with_corrected_reference(self):
        o = self.review("K1")
        self.decide(o, decision="approve", payment_reference="K1X")
        o.refresh_from_db()
        self.assertEqual((o.status, o.payment_reference, o.payment_confirmed_by), (S.PAID, "K1X", self.staff))

    def test_reject_needs_reason_and_returns_to_awaiting(self):
        o = self.review("K2")
        self.decide(o, decision="reject")
        o.refresh_from_db()
        self.assertEqual(o.status, S.PAYMENT_REVIEW)
        self.decide(o, decision="reject", reason="нет платежа")
        o.refresh_from_db()
        self.assertEqual((o.status, o.payment_reference), (S.AWAITING_PAYMENT, ""))

    def test_stale_refused(self):
        o = self.review("K3")
        self.decide(o, decision="approve", submitted_at="2020-01-01T00:00:00+00:00")
        o.refresh_from_db()
        self.assertEqual(o.status, S.PAYMENT_REVIEW)

    def test_kpis_and_pages(self):
        a, b = self.review("A"), self.review("B", qty=2)
        self.decide(a, decision="approve")
        k = kpis()
        self.assertEqual((k["review_count"], k["review_sum"], k["today"], k["d7"], k["d30"]), (1, 1000, 500, 500, 500))
        self.assertContains(self.client.get(reverse("store_admin_payments")), "CQC-")
        r = self.client.get(reverse("store_admin_payments"), {"result": "paid", "export": "csv"})
        self.assertIn("CQC-00001", r.content.decode())
        self.assertEqual(OrderEvent.objects.filter(to_status=S.PAID).count(), 1)

    def test_non_staff_403(self):
        self.client.force_login(self.plain)
        for name in ("store_admin_payments", "store_admin_analytics"):
            self.assertEqual(self.client.get(reverse(name)).status_code, 403)


class AnalyticsTests(Base):
    def deliver(self, ref, qty, cost):
        o = self.review(ref, qty)
        services.transition(o, S.PAID, actor=self.staff, note="Без оплаты: тест")
        services.transition(o, S.DELIVERED, actor=self.staff, supplier_reference="SO" if cost is not None else "", supplier_cost_coins=cost, note="ок")
        return o

    def test_numbers(self):
        self.deliver("A", 2, 700)
        self.deliver("B", 1, None)
        self.review("C")
        SupplierLedger.objects.create(kind="topup", amount_coins=5000, actor=self.staff)
        d = compute("all")
        self.assertEqual((d["revenue"], d["delivered_count"], d["avg_check"]), (1500, 2, 750))
        self.assertEqual((d["margin"], d["margin_pct"], d["margin_orders"]), (None, None, 1))  # no coin rate yet
        self.assertEqual(d["cost_coins"], 700)
        StoreSettings.objects.update_or_create(pk=1, defaults={"coin_rate_kzt": 1})
        self.assertEqual(compute("all")["margin"], 300)
        self.assertEqual(d["supplier_balance"], 4300)
        self.assertEqual([r["value"] for r in d["funnel"]], [3, 2, 2])
        self.assertEqual(d["products"][0]["value"], 3)
        self.assertEqual(d["daily"][-1]["value"], 1500)
        self.assertEqual(d["daily"][-1]["w"], 100)
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get(reverse("store_admin_analytics"), {"period": "7d"}).status_code, 200)
