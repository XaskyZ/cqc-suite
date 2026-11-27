# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from store.models import Order, Product, StoreSettings

S = Order.Status


class CheckoutTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.staff = User.objects.create(username="admin", is_staff=True)
        self.staff.groups.add(__import__("django.contrib.auth.models", fromlist=["Group"]).Group.objects.get_or_create(name="store_operator")[0])
        self.product = Product.objects.create(code="d86", base=78, bonus=8, price_kzt=589, max_qty=3)
        self.client.force_login(self.staff)
        self.url = reverse("store_checkout")

    def token(self):
        self.client.get(self.url, {"product": "d86"})
        return self.client.session["store_form_tokens"][-1]

    def data(self, **kw):
        data = {"product": "d86", "step": "create", "token": self.token(), "game_id": "123456789 (1234)",
                "zone_id": "", "quantity": "2", "confirmed": "1"}
        data.update(kw)
        return data

    def make_order(self):
        self.client.post(self.url, self.data())
        return Order.objects.get()

    def test_create_order_and_idempotent(self):
        data = self.data(save_account="1")
        r1 = self.client.post(self.url, data)
        r2 = self.client.post(self.url, data)
        self.assertEqual(Order.objects.count(), 1)
        order = Order.objects.get()
        self.assertEqual((order.game_id, order.zone_id, order.amount_kzt), ("123456789", "1234", 1178))
        self.assertEqual(r1.url, r2.url)
        self.assertEqual(self.staff.store_accounts.count(), 1)

    def test_wrong_ids_and_quantity(self):
        for kw in ({"game_id": "abc"}, {"quantity": "4"}, {"quantity": "0"}):
            self.assertEqual(self.client.post(self.url, self.data(**kw)).status_code, 400)
        self.assertEqual(Order.objects.count(), 0)

    def test_confirm_required(self):
        self.assertEqual(self.client.post(self.url, self.data(confirmed="")).status_code, 400)
        self.assertEqual(Order.objects.count(), 0)

    def test_pay_review_and_duplicate_reference(self):
        order = self.make_order()
        url = reverse("store_order_pay", args=[order.id])
        self.assertEqual(self.client.get(url).status_code, 200)
        self.client.post(url, {"payment_reference": "REF1"})
        order.refresh_from_db()
        self.assertEqual((order.status, order.payment_reference), (S.PAYMENT_REVIEW, "REF1"))
        o2 = Order.objects.create(number=99, user=self.staff, product=self.product, unit_price_kzt=1, amount_kzt=1, game_id="1", zone_id="2",
                                  expires_at=timezone.now() + timedelta(minutes=5))
        r = self.client.post(reverse("store_order_pay", args=[o2.id]), {"payment_reference": "REF1"}, follow=True)
        o2.refresh_from_db()
        self.assertEqual(o2.status, S.AWAITING_PAYMENT)
        self.assertContains(r, "Номер операции не принят")

    def test_other_user_404(self):
        order = self.make_order()
        buyer = get_user_model().objects.create(username="buyer")
        StoreSettings.objects.update_or_create(pk=1, defaults={"public_enabled": True})
        self.client.force_login(buyer)
        self.assertEqual(self.client.get(reverse("store_order_pay", args=[order.id])).status_code, 404)

    def test_expired_refuses_payment(self):
        order = self.make_order()
        Order.objects.filter(pk=order.pk).update(expires_at=timezone.now() - timedelta(minutes=1))
        r = self.client.post(reverse("store_order_pay", args=[order.id]), {"payment_reference": "LATE"}, follow=True)
        order.refresh_from_db()
        self.assertNotEqual(order.status, S.PAYMENT_REVIEW)
        self.assertContains(r, "истекло")

    def test_cancel(self):
        order = self.make_order()
        self.client.post(reverse("store_order_pay", args=[order.id]), {"action": "cancel"})
        order.refresh_from_db()
        self.assertEqual(order.status, S.CANCELLED)
