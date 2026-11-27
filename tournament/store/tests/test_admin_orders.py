# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from store import services
from store.models import Order, OrderEvent, Product

S = Order.Status


class AdminOrdersTests(TestCase):
    def setUp(self):
        U = get_user_model()
        self.staff = U.objects.create(username="admin", is_staff=True)
        self.staff.groups.add(__import__("django.contrib.auth.models", fromlist=["Group"]).Group.objects.get_or_create(name="store_operator")[0])
        self.user = U.objects.create(username="buyer")
        self.product = Product.objects.create(code="d86", base=78, bonus=8, price_kzt=589, max_qty=5)
        self.client.force_login(self.staff)

    def order(self, **kw):
        d = dict(user=self.user, product=self.product, quantity=1, game_id="111", zone_id="22", nickname="=Evil",
                 channel=Order.Channel.ADMIN, actor=self.staff)
        d.update(kw)
        return services.create_order(**d)

    def act(self, order, to, **data):
        return self.client.post(reverse("store_admin_order_action", args=[order.pk]), {"to": to, **data}, follow=True)

    def test_non_staff_403(self):
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(reverse("store_admin_orders")).status_code, 403)
        self.assertEqual(self.client.get(reverse("store_admin_manual")).status_code, 403)

    def test_filters_and_csv(self):
        a = self.order()
        b = self.order(game_id="999", nickname="Bob")
        services.transition(b, S.PAID, actor=self.staff, note="Без оплаты: тест")
        url = reverse("store_admin_orders")
        self.assertContains(self.client.get(url), a.code)
        r = self.client.get(url, {"status": "paid"})
        self.assertContains(r, b.code)
        self.assertNotContains(r, a.code)
        r = self.client.get(url, {"q": "999"})
        self.assertContains(r, b.code)
        self.assertNotContains(r, a.code)
        self.assertNotContains(self.client.get(url, {"channel": "web"}), a.code)
        csv = self.client.get(url, {"export": "csv"}).content.decode()
        self.assertIn("'=Evil", csv)
        self.assertIn(a.code, csv)

    def test_detail_and_actions(self):
        o = self.order()
        self.assertContains(self.client.get(reverse("store_admin_order", args=[o.pk])), "Закупить на Smile One")
        self.act(o, "paid", payment_reference="K1")
        self.act(o, "purchasing")
        self.act(o, "delivered", supplier_reference="SO-1", supplier_cost_coins="500")
        o.refresh_from_db()
        self.assertEqual((o.status, o.supplier_cost_coins, o.payment_reference), (S.DELIVERED, 500, "K1"))
        self.act(o, "refunded", note="возврат")
        o.refresh_from_db()
        self.assertEqual(o.status, S.REFUNDED)

    def test_reason_required_and_invalid_transition(self):
        o = self.order()
        self.assertContains(self.act(o, "cancelled"), "Укажите причину")
        self.assertContains(self.act(o, "delivered", note="x"), "Нельзя перевести")
        o.refresh_from_db()
        self.assertEqual(o.status, S.AWAITING_PAYMENT)

    def test_note(self):
        o = self.order()
        self.client.post(reverse("store_admin_order_note", args=[o.pk]), {"note": "позвонил"})
        self.assertTrue(OrderEvent.objects.filter(order=o, action="note", note="позвонил").exists())

    def test_manual_paid_and_delivered(self):
        self.staff.is_superuser = True
        self.staff.save()
        url = reverse("store_admin_manual")
        base = {"product": self.product.pk, "quantity": "2", "game_id": "5", "zone_id": "6", "reason": "приз", "username": "buyer"}
        self.client.post(url, {**base, "no_payment": "1"})
        o = Order.objects.get(number=1)
        self.assertEqual((o.status, o.channel, o.user), (S.PAID, "admin", self.user))
        self.client.post(url, {**base, "already_issued": "1", "supplier_reference": "SO-9"})
        o2 = Order.objects.get(number=2)
        self.assertEqual((o2.status, o2.supplier_reference), (S.DELIVERED, "SO-9"))
        self.assertContains(self.client.post(url, {**base, "reason": ""}), "Укажите причину")
        self.assertContains(self.client.post(url, {**base, "username": "nobody"}), "не найден")
