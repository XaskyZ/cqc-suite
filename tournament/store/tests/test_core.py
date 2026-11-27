# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase
from django.urls import reverse

from store import services
from store.access import ADMIN_TABS
from store.models import Order, OrderEvent, Product, StoreSettings, SupplierLedger

S = Order.Status


def make_product(**kw):
    data = dict(code="d86", base=78, bonus=8, price_kzt=589, max_qty=5)
    data.update(kw)
    return Product.objects.create(**data)


class StoreCoreTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.staff = User.objects.create(username="admin", is_staff=True)
        self.staff.groups.add(__import__("django.contrib.auth.models", fromlist=["Group"]).Group.objects.get_or_create(name="store_operator")[0])
        self.user = User.objects.create(username="buyer")
        self.product = make_product()

    def test_parse_account(self):
        self.assertEqual(services.parse_account("123456789 (1234)"), ("123456789", "1234"))
        self.assertEqual(services.parse_account("123456789", "1234"), ("123456789", "1234"))
        with self.assertRaises(ValidationError):
            services.parse_account("abc", "1")
        with self.assertRaises(ValidationError):
            services.parse_account("1 (2)", "3")

    def test_closed_store_blocks_customers(self):
        with self.assertRaises(PermissionDenied):
            services.create_order(user=self.user, product=self.product, quantity=1, game_id="1", zone_id="2")
        StoreSettings.objects.update_or_create(pk=1, defaults={"public_enabled": True})
        order = services.create_order(user=self.user, product=self.product, quantity=2, game_id="1", zone_id="2")
        self.assertEqual((order.amount_kzt, order.number, order.code), (1178, 1, "CQC-00001"))

    def test_full_flow_and_journal(self):
        order = services.create_order(user=self.staff, product=self.product, quantity=1, game_id="5", zone_id="6")
        services.transition(order, S.PAYMENT_REVIEW, actor=self.staff, role="customer", payment_reference="KASPI-1")
        services.transition(order, S.PAID, actor=self.staff.__class__.objects.create(username="root", is_staff=True, is_superuser=True), note="Без оплаты: тест")
        services.transition(order, S.PURCHASING, actor=self.staff)
        services.transition(order, S.DELIVERED, actor=self.staff, supplier_reference="SO-77", supplier_cost_coins=500)
        order.refresh_from_db()
        self.assertEqual(order.status, S.DELIVERED)
        self.assertFalse(order.manual)
        self.assertEqual(OrderEvent.objects.filter(order=order).count(), 5)
        self.assertEqual(SupplierLedger.objects.get(order=order).amount_coins, -500)
        with self.assertRaises(ValidationError):
            OrderEvent.objects.filter(order=order).delete()

    def test_invalid_transitions_and_roles(self):
        order = services.create_order(user=self.staff, product=self.product, quantity=1, game_id="5", zone_id="6")
        with self.assertRaises(ValidationError):
            services.transition(order, S.DELIVERED, actor=self.staff, note="x")
        with self.assertRaises(PermissionDenied):
            services.transition(order, S.PAID, actor=self.user)
        with self.assertRaises(ValidationError):
            services.transition(order, S.CANCELLED, actor=self.staff)  # staff needs a reason

    def test_manual_issue_requires_note(self):
        order = services.create_order(user=None, product=self.product, quantity=1, game_id="5", zone_id="6",
                                      channel=Order.Channel.ADMIN, actor=self.staff, note="Приз за турнир")
        services.transition(order, S.PAID, actor=self.staff, note="Без оплаты: приз")
        with self.assertRaises(ValidationError):
            services.transition(order, S.DELIVERED, actor=self.staff)
        services.transition(order, S.DELIVERED, actor=self.staff, note="Выдано вручную")
        order.refresh_from_db()
        self.assertTrue(order.manual)

    def test_duplicate_payment_reference_refused(self):
        a = services.create_order(user=self.staff, product=self.product, quantity=1, game_id="5", zone_id="6")
        b = services.create_order(user=self.staff, product=self.product, quantity=1, game_id="5", zone_id="6")
        services.transition(a, S.PAYMENT_REVIEW, actor=self.staff, role="customer", payment_reference="K1")
        with self.assertRaises(ValidationError):
            services.transition(b, S.PAYMENT_REVIEW, actor=self.staff, role="customer", payment_reference="K1")


class StoreSkeletonTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.staff = User.objects.create(username="admin", is_staff=True)
        self.staff.groups.add(__import__("django.contrib.auth.models", fromlist=["Group"]).Group.objects.get_or_create(name="store_operator")[0])
        self.user = User.objects.create(username="buyer")

    def test_all_pages_staff_only(self):
        names = ["store_home", "store_orders"] + [name for name, _ in ADMIN_TABS]
        # Mini App shell is public HTML; its data API is guarded by Telegram initData (see test_miniapp).
        self.assertEqual(self.client.get(reverse("store_miniapp")).status_code, 200)
        for name in names:
            self.assertEqual(self.client.get(reverse(name)).status_code, 302, name)
        self.client.force_login(self.user)
        for name in names:
            self.assertEqual(self.client.get(reverse(name)).status_code, 403, name)
        self.client.force_login(self.staff)
        for name in names:
            self.assertEqual(self.client.get(reverse(name)).status_code, 200, name)
