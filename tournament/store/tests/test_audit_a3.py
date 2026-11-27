# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
"""Audit wave 1, block A3: store money, checkout and catalog."""
import re
from unittest import mock

from django.contrib.admin.models import LogEntry
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError
from django.test import TestCase
from django.urls import reverse

from store import loyalty, services
from store.models import Coupon, Order, OrderEvent, OrderItem, Product, StoreSettings, WalletEntry

User = get_user_model()
S = Order.Status


class Base(TestCase):
    def setUp(self):
        StoreSettings.objects.update_or_create(pk=1, defaults={"public_enabled": True})
        self.root = User.objects.create(username="root", is_staff=True, is_superuser=True)
        self.buyer = User.objects.create(username="buyer")
        self.p = Product.objects.create(code="d86", base=78, bonus=8, price_kzt=1000, max_qty=5)


class DeleteProductTests(Base):
    def _order_item_only(self):
        o = services.create_order(user=self.buyer, product=self.p, quantity=1, game_id="123456", zone_id="1234")
        Order.objects.filter(pk=o.pk).update(product=Product.objects.create(code="other", base=1, price_kzt=10))
        return o

    def test_product_only_in_order_item_is_not_deleted_and_no_500(self):
        self._order_item_only()
        self.client.force_login(self.root)
        r = self.client.post(reverse("store_admin_product_delete", args=[self.p.pk]), follow=True)
        self.assertEqual(r.status_code, 200)
        self.assertTrue(Product.objects.filter(pk=self.p.pk).exists())
        self.assertContains(r, "снимите его с продажи")

    def test_protected_error_is_caught(self):
        self.client.force_login(self.root)
        from django.db.models import ProtectedError
        with mock.patch("store.admin_catalog._in_use", return_value=False), \
                mock.patch.object(Product, "delete", side_effect=ProtectedError("x", [])):
            r = self.client.post(reverse("store_admin_product_delete", args=[self.p.pk]), follow=True)
        self.assertContains(r, "снимите его с продажи")

    def test_no_delete_button_when_used(self):
        self._order_item_only()
        self.client.force_login(self.root)
        r = self.client.get(reverse("store_admin_product_edit", args=[self.p.pk]))
        self.assertNotContains(r, "Удалить товар")


class LateEntryTests(Base):
    def _expired_order(self, wallet=300):
        WalletEntry.objects.create(user=self.buyer, kind=WalletEntry.Kind.PRIZE, amount_kzt=wallet)
        Coupon.objects.create(user=self.buyer, percent=10, source="tier:2026-11:1")
        o = services.create_order(user=self.buyer, product=self.p, quantity=1, game_id="123456", zone_id="1234", use_wallet=True)
        self.assertEqual((o.discount_kzt, o.wallet_kzt), (100, wallet))
        services.transition(o, S.EXPIRED, role="system")
        self.assertEqual(loyalty.balance(self.buyer), wallet)
        self.assertFalse(Coupon.objects.get(user=self.buyer).order_id)
        return o

    def test_expired_to_paid_retakes_wallet_and_coupon(self):
        o = self._expired_order()
        services.transition(o, S.PAID, actor=self.root, payment_reference="R1", note="поздно")
        self.assertEqual(loyalty.balance(self.buyer), 0)
        self.assertEqual(Coupon.objects.get(user=self.buyer).order_id, o.pk)

    def test_expired_review_paid_takes_wallet_once(self):
        o = self._expired_order()
        services.transition(o, S.PAYMENT_REVIEW, actor=self.root, payment_reference="R2")
        self.assertEqual(loyalty.balance(self.buyer), 0)
        services.transition(o, S.PAID, actor=self.root)
        self.assertEqual(loyalty.balance(self.buyer), 0)
        self.assertEqual(Coupon.objects.get(user=self.buyer).order_id, o.pk)

    def test_insufficient_balance_blocks_and_keeps_status(self):
        o = self._expired_order()
        loyalty.credit(self.buyer, -250, WalletEntry.Kind.ADJUST, note="spent")
        with self.assertRaises(ValidationError):
            services.transition(o, S.PAID, actor=self.root, payment_reference="R3", note="поздно")
        o.refresh_from_db()
        self.assertEqual(o.status, S.EXPIRED)
        self.assertEqual(loyalty.balance(self.buyer), 50)

    def test_coupon_taken_by_other_order_logged(self):
        o = self._expired_order()
        o2 = services.create_order(user=self.buyer, product=self.p, quantity=1, game_id="123456", zone_id="1234")
        self.assertEqual(o2.discount_kzt, 100)  # the freed coupon went to the new order
        services.transition(o, S.PAID, actor=self.root, payment_reference="R4", note="поздно")
        self.assertEqual(Coupon.objects.get(user=self.buyer).order_id, o2.pk)
        self.assertTrue(OrderEvent.objects.filter(order=o, action="coupon_not_restored").exists())
        o.refresh_from_db()
        self.assertEqual(o.discount_kzt, 100)


class CheckoutPreviewTests(Base):
    def _confirm_and_create(self):
        self.client.force_login(self.buyer)
        data = {"product": self.p.code, "game_id": "123456", "zone_id": "1234", "quantity": "2"}
        r = self.client.post(reverse("store_checkout"), data)
        self.assertEqual(r.status_code, 200)
        html = r.content.decode()
        total = int(re.search(r"Итого к оплате</dt><dd><strong>(\d+) ₸", html).group(1))
        token = re.search(r'name="token" value="([^"]+)"', html).group(1)
        self.client.post(reverse("store_checkout"), {**data, "step": "create", "token": token, "confirmed": "1"})
        return html, total, Order.objects.get(user=self.buyer)

    def test_screen_total_equals_order_amount_without_coupon(self):
        html, total, order = self._confirm_and_create()
        self.assertEqual(total, order.amount_kzt)
        self.assertEqual(total, 2000)
        self.assertNotIn("Купон", html)

    def test_screen_total_equals_order_amount_with_coupon(self):
        Coupon.objects.create(user=self.buyer, percent=5, source="tier:2026-11:1")
        html, total, order = self._confirm_and_create()
        self.assertEqual(total, order.amount_kzt)
        self.assertEqual(total, 1900)
        self.assertIn("Купон −5%", html)
        self.assertIn("2000 ₸", html)
        self.assertIn("−100 ₸", html)

    def test_preview_has_no_side_effects(self):
        c = Coupon.objects.create(user=self.buyer, percent=5, source="tier:2026-11:1")
        loyalty.preview(self.buyer, 2000)
        c.refresh_from_db()
        self.assertIsNone(c.order_id)


class CountdownTests(Base):
    def test_pay_page_has_server_remaining_seconds(self):
        o = services.create_order(user=self.buyer, product=self.p, quantity=1, game_id="123456", zone_id="1234")
        self.client.force_login(self.buyer)
        html = self.client.get(reverse("store_order_pay", args=[o.id])).content.decode()
        left = int(re.search(r'data-remaining-seconds="(\d+)"', html).group(1))
        ttl = StoreSettings.load().order_ttl_minutes * 60
        self.assertTrue(ttl - 30 <= left <= ttl, (left, ttl))


class PaymentReferenceRaceTests(Base):
    def test_unique_index_violation_becomes_validation_error(self):
        o1 = services.create_order(user=self.buyer, product=self.p, quantity=1, game_id="123456", zone_id="1234")
        o2 = services.create_order(user=self.buyer, product=self.p, quantity=1, game_id="123456", zone_id="1234")
        services.transition(o1, S.PAYMENT_REVIEW, actor=self.buyer, role="customer", payment_reference="DUP1")
        real = Order.objects.exclude
        fake = mock.Mock()
        fake.filter.return_value.exists.return_value = False
        with mock.patch.object(Order.objects, "exclude", return_value=fake):
            with self.assertRaises(ValidationError) as cm:
                services.transition(o2, S.PAYMENT_REVIEW, actor=self.buyer, role="customer", payment_reference="DUP1")
        self.assertNotIsInstance(cm.exception, IntegrityError)
        self.assertIn("уже использован", " ".join(cm.exception.messages))
        o2.refresh_from_db()
        self.assertEqual(o2.status, S.AWAITING_PAYMENT)


class WalletAdjustTests(Base):
    def test_negative_balance_refused_and_ok_path(self):
        WalletEntry.objects.create(user=self.buyer, kind=WalletEntry.Kind.PRIZE, amount_kzt=100)
        self.client.force_login(self.root)
        url = reverse("store_admin_customer_wallet", args=[self.buyer.pk])
        self.client.post(url, {"amount": "-500", "note": "x", "kind": "adjust"})
        self.assertEqual(loyalty.balance(self.buyer), 100)
        self.client.post(url, {"amount": "-40", "note": "x", "kind": "adjust"})
        self.assertEqual(loyalty.balance(self.buyer), 60)


class PriceLogTests(Base):
    def test_price_change_is_logged(self):
        self.client.force_login(self.root)
        data = {"code": "d86", "kind": self.p.kind, "title_ru": "", "title_kz": "", "base": 78, "bonus": 8, "price_kzt": 1234,
                "max_qty": 5, "tag": "", "detail": "", "supplier_label": "", "supplier_product_id": "", "active": "on", "sort": 0}
        r = self.client.post(reverse("store_admin_product_edit", args=[self.p.pk]), data)
        self.assertEqual(r.status_code, 302, getattr(r, "context", None) and r.context["form"].errors)
        self.assertTrue(LogEntry.objects.filter(object_id=str(self.p.pk), change_message="Цена: 1000 → 1234 ₸").exists())
        self.client.post(reverse("store_admin_product_edit", args=[self.p.pk]), data)
        self.assertEqual(LogEntry.objects.filter(object_id=str(self.p.pk)).count(), 1)
