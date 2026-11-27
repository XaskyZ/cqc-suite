# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from arena.models import TelegramIdentity
from store import services
from store.models import Order, OrderEvent, Product, StoreAccount, StoreSettings

S = Order.Status


class AdminMiscTests(TestCase):
    def setUp(self):
        U = get_user_model()
        self.root = U.objects.create_superuser("root", password="x"); __import__("store.access", fromlist=["x"]).operator_group().user_set.add(self.root)
        self.staff = U.objects.create(username="staff", is_staff=True)
        self.staff.groups.add(__import__("django.contrib.auth.models", fromlist=["Group"]).Group.objects.get_or_create(name="store_operator")[0])
        self.buyer = U.objects.create(username="buyer")
        TelegramIdentity.objects.create(user=self.buyer, telegram_id=5, username="buyer_tg")
        self.product = Product.objects.create(code="d1", base=10, price_kzt=100)
        StoreSettings.objects.update_or_create(pk=1, defaults={"public_enabled": True})
        self.o1 = services.create_order(user=self.buyer, product=self.product, quantity=2, game_id="1", zone_id="2")
        self.o2 = services.create_order(user=self.buyer, product=self.product, quantity=1, game_id="1", zone_id="2")
        Order.objects.filter(pk=self.o1.pk).update(status=S.DELIVERED)
        StoreAccount.objects.create(user=self.buyer, game_id="1", zone_id="2")

    def test_customers(self):
        self.client.force_login(self.staff)
        r = self.client.get(reverse("store_admin_customers"))
        row = r.context["rows"][0]
        self.assertEqual((row["user"].orders_count, row["user"].delivered_sum, row["user"].accounts_count, row["tg"]),
                         (2, 200, 1, "@buyer_tg"))
        self.assertEqual(len(self.client.get(reverse("store_admin_customers"), {"q": "zzz"}).context["rows"]), 0)
        r = self.client.get(reverse("store_admin_customer", args=[self.buyer.pk]))
        self.assertEqual((r.status_code, r.context["ltv"]), (200, 200))
        self.assertEqual(self.client.get(reverse("store_admin_customer", args=[self.staff.pk])).status_code, 404)

    def test_journal_filters_and_csv(self):
        OrderEvent.objects.create(order=self.o1, actor=self.staff, action="=cmd", to_status="paid", note="@x")
        self.client.force_login(self.staff)
        url = reverse("store_admin_journal")
        self.assertEqual(self.client.get(url).status_code, 200)
        count = lambda p: len(self.client.get(url, p).context["page"].object_list)
        self.assertEqual(count({"actor": "staff"}), 1)
        self.assertEqual(count({"code": self.o2.code}), OrderEvent.objects.filter(order=self.o2).count())
        self.assertEqual(count({"to_status": "paid"}), 1)
        today = timezone.localdate().isoformat()
        self.assertEqual(count({"date_from": today, "date_to": today, "actor": "staff"}), 1)
        csv_text = self.client.get(url, {"export": "csv"}).content.decode("utf-8")
        self.assertIn("'=cmd", csv_text)
        self.assertIn("'@x", csv_text)

    def test_settings_validation(self):
        self.staff.is_superuser = True
        self.staff.save()
        self.client.force_login(self.staff)
        url = reverse("store_admin_settings")
        base = {"kaspi_url": "https://pay.kaspi.kz/pay/abc", "supplier_url": "https://www.smile.one/x",
                "support_contact": "", "order_ttl_minutes": 15}
        for bad in ({"kaspi_url": "https://evil.com/"}, {"kaspi_url": "http://pay.kaspi.kz/x"},
                    {"supplier_url": "https://smile.one.evil.com/"}, {"order_ttl_minutes": 3}, {"order_ttl_minutes": 121}):
            self.assertEqual(self.client.post(url, {**base, **bad}).status_code, 200, bad)
        self.assertEqual(self.client.post(url, base).status_code, 302)
        self.assertEqual(StoreSettings.load().kaspi_url, "https://pay.kaspi.kz/pay/abc")

    def test_public_toggle(self):
        url = reverse("store_admin_settings_public")
        self.client.force_login(self.staff)
        self.assertEqual(self.client.post(url, {"confirm": "on"}).status_code, 403)
        self.client.force_login(self.root)
        self.client.post(url, {})
        self.assertTrue(StoreSettings.load().public_enabled)
        self.client.post(url, {"confirm": "on"})
        self.assertFalse(StoreSettings.load().public_enabled)

    def test_expire_action(self):
        Order.objects.filter(pk=self.o2.pk).update(expires_at=timezone.now() - timedelta(minutes=1))
        url = reverse("store_admin_settings_expire")
        self.client.force_login(self.staff)
        self.assertEqual(self.client.post(url).status_code, 403)
        self.client.force_login(self.root)
        self.client.post(url)
        self.o2.refresh_from_db()
        self.assertEqual(self.o2.status, S.EXPIRED)

    def test_django_admin_pages(self):
        self.client.force_login(self.root)
        for m in ("product", "order", "orderevent", "supplierledger"):
            self.assertEqual(self.client.get(f"/admin/store/{m}/").status_code, 200, m)
        self.assertEqual(self.client.get(f"/admin/store/order/{self.o1.pk}/delete/").status_code, 403)
