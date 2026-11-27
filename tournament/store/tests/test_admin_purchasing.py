# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from store import services
from store.models import Order, Product, SupplierLedger

S = Order.Status


class DeskTests(TestCase):
    def setUp(self):
        U = get_user_model()
        self.staff = U.objects.create(username="adm", is_staff=True)
        self.staff.groups.add(__import__("django.contrib.auth.models", fromlist=["Group"]).Group.objects.get_or_create(name="store_operator")[0])
        self.root = U.objects.create(username="root", is_staff=True, is_superuser=True); __import__("store.access", fromlist=["x"]).operator_group().user_set.add(self.root)
        self.user = U.objects.create(username="u")
        self.product = Product.objects.create(code="d86", base=78, bonus=8, price_kzt=589, cost_coins=500, max_qty=50, supplier_label="86 Diamonds")
        self.client.force_login(self.staff)

    def paid(self, qty=1, age=0):
        o = services.create_order(user=self.staff, product=self.product, quantity=qty, game_id="123", zone_id="45")
        Order.objects.filter(pk=o.pk).update(user=self.user)
        services.transition(o, S.PAID, actor=self.staff, note="Без оплаты: тест")
        Order.objects.filter(pk=o.pk).update(payment_confirmed_at=timezone.now() - timedelta(minutes=age))
        return Order.objects.get(pk=o.pk)

    def step(self, o, **data):
        return self.client.post(reverse("store_admin_purchase_step", args=[o.id]), data)

    def test_queue_order_and_content(self):
        new, old = self.paid(age=1), self.paid(age=50)
        resp = self.client.get(reverse("store_admin_purchasing"))
        self.assertEqual([o.pk for o in resp.context["paid"]], [old.pk, new.pk])
        self.assertContains(resp, "86 Diamonds × 1")
        self.assertEqual(resp.context["groups"][0]["qty"], 2)

    def test_transitions_and_delivery_ledger(self):
        o = self.paid(qty=2)
        self.step(o, action="claim")
        o.refresh_from_db()
        self.assertEqual(o.status, S.PURCHASING)
        self.step(o, action="release")
        o.refresh_from_db()
        self.assertEqual(o.status, S.PAID)
        self.step(o, action="claim")
        self.step(o, action="deliver", supplier_reference="")
        o.refresh_from_db()
        self.assertEqual(o.status, S.PURCHASING)
        self.step(o, action="deliver", supplier_reference="SO1", supplier_cost_coins="1000", note="ок")
        o.refresh_from_db()
        self.assertEqual(o.status, S.DELIVERED)
        self.assertEqual(SupplierLedger.objects.get(order=o).amount_coins, -1000)

    def test_fail_requires_reason(self):
        o = self.paid()
        self.step(o, action="claim")
        self.step(o, action="fail", note="")
        o.refresh_from_db()
        self.assertEqual(o.status, S.PURCHASING)
        self.step(o, action="fail", note="нет в наличии")
        o.refresh_from_db()
        self.assertEqual(o.status, S.FAILED)

    def test_ledger_balance_and_adjust(self):
        url = reverse("store_admin_ledger")
        self.client.post(url, {"kind": "topup", "amount_coins": "5000"})
        self.client.post(url, {"kind": "adjust", "amount_coins": "-100", "note": "x"})
        self.assertEqual(SupplierLedger.objects.count(), 1)
        self.client.force_login(self.root)
        self.client.post(url, {"kind": "adjust", "amount_coins": "-100", "note": "x"})
        self.assertEqual(self.client.get(url).context["balance"], 4900)
        self.paid(qty=20)
        self.assertTrue(self.client.get(url).context["low_balance"])

    def test_non_staff_forbidden(self):
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(reverse("store_admin_purchasing")).status_code, 403)
        self.assertEqual(self.client.get(reverse("store_admin_ledger")).status_code, 403)
