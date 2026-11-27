# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from store import services
from store.models import Order, Product, StoreAccount, StoreSettings

S = Order.Status


class OrdersViewTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.staff = User.objects.create(username="admin", is_staff=True)
        self.staff.groups.add(__import__("django.contrib.auth.models", fromlist=["Group"]).Group.objects.get_or_create(name="store_operator")[0])
        self.other = User.objects.create(username="other", is_staff=True)
        self.other.groups.add(__import__("django.contrib.auth.models", fromlist=["Group"]).Group.objects.get_or_create(name="store_operator")[0])
        self.product = Product.objects.create(code="d86", base=78, bonus=8, price_kzt=589)
        self.order = services.create_order(user=self.staff, product=self.product, quantity=1, game_id="5", zone_id="6")
        self.foreign = services.create_order(user=self.other, product=self.product, quantity=1, game_id="7", zone_id="8")
        self.client.force_login(self.staff)

    def test_list_only_own(self):
        r = self.client.get(reverse("store_orders") + "?f=all")
        self.assertContains(r, self.order.code)
        self.assertNotContains(r, self.foreign.code)

    def test_detail_hides_staff_note(self):
        Order.objects.filter(pk=self.order.pk).update(staff_note="SECRET-NOTE")
        services.add_note(self.order, self.staff, "SECRET-EVENT")
        r = self.client.get(reverse("store_order_detail", args=[self.order.id]))
        self.assertEqual(r.status_code, 200)
        self.assertNotContains(r, "SECRET")

    def test_foreign_order_404_for_non_staff(self):
        StoreSettings.objects.update_or_create(pk=1, defaults={"public_enabled": True})
        user = get_user_model().objects.create(username="plain")
        self.client.force_login(user)
        r = self.client.get(reverse("store_order_detail", args=[self.order.id]))
        self.assertEqual(r.status_code, 404)

    def test_cancel_only_when_awaiting(self):
        self.client.post(reverse("store_order_cancel", args=[self.order.id]))
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, S.CANCELLED)
        services.transition(self.foreign, S.PAID, actor=self.staff, note="Без оплаты: тест")
        self.client.force_login(self.other)
        self.client.post(reverse("store_order_cancel", args=[self.foreign.id]))
        self.foreign.refresh_from_db()
        self.assertEqual(self.foreign.status, S.PAID)

    def test_repeat_redirect(self):
        r = self.client.post(reverse("store_order_repeat", args=[self.order.id]))
        self.assertEqual(r.status_code, 302)
        self.assertIn("product=d86", r["Location"])

    def test_accounts_crud_scoped(self):
        url = reverse("store_accounts")
        self.client.post(url, {"action": "add", "game_id": "111", "zone_id": "22", "label": "main"})
        acc = StoreAccount.objects.get(user=self.staff)
        self.client.post(url, {"action": "rename", "id": acc.pk, "label": "alt"})
        acc.refresh_from_db()
        self.assertEqual(acc.label, "alt")
        foreign = StoreAccount.objects.create(user=self.other, game_id="9", zone_id="9")
        self.client.post(url, {"action": "delete", "id": foreign.pk})
        self.assertTrue(StoreAccount.objects.filter(pk=foreign.pk).exists())
        self.client.post(url, {"action": "delete", "id": acc.pk})
        self.assertFalse(StoreAccount.objects.filter(pk=acc.pk).exists())
