# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
"""Audit wave 2, store buyer side: soft notice about an open unpaid order (B4), Mini App opened outside Telegram (B6),
honest catalog and pass checkout texts (B20)."""
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from store import services
from store.models import Order, Product, StoreSettings

User = get_user_model()
S = Order.Status


class Base(TestCase):
    def setUp(self):
        StoreSettings.objects.update_or_create(pk=StoreSettings.load().pk, defaults={"public_enabled": True})
        self.buyer = User.objects.create_user("buyer")
        self.pack = Product.objects.create(code="d55", base=50, bonus=5, price_kzt=374, max_qty=5)
        self.client.force_login(self.buyer)

    def checkout(self, code):
        return self.client.get(reverse("store_checkout") + f"?product={code}")


class OpenOrderNoticeTests(Base):
    """B4: an open unpaid order is pointed out, but a new order is never blocked."""

    def test_notice_with_open_order_and_new_order_still_created(self):
        old = services.create_order(user=self.buyer, product=self.pack, game_id="123456", zone_id="1234")
        page = self.checkout("d55")
        self.assertContains(page, f"У вас уже есть неоплаченный заказ {old.code}")
        self.assertContains(page, reverse("store_order_pay", kwargs={"order_id": old.pk}))
        response = self.client.post(reverse("store_checkout"), {
            "product": "d55", "step": "create", "token": page.context["token"], "game_id": "123456", "zone_id": "1234",
            "quantity": "1", "confirmed": "1"})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Order.objects.filter(user=self.buyer, status=S.AWAITING_PAYMENT).count(), 2)

    def test_expired_order_is_settled_first_and_not_announced(self):
        old = services.create_order(user=self.buyer, product=self.pack, game_id="123456", zone_id="1234")
        Order.objects.filter(pk=old.pk).update(expires_at=timezone.now() - timedelta(minutes=1))
        page = self.checkout("d55")
        self.assertNotContains(page, "неоплаченный заказ")
        old.refresh_from_db()
        self.assertEqual(old.status, S.EXPIRED)

    def test_no_notice_without_orders(self):
        self.assertNotContains(self.checkout("d55"), "неоплаченный заказ")


class HonestCatalogTests(Base):
    """B20: «55 алм. (50 + 5 бонус)», and a pass shows no diamond count on checkout."""

    def test_catalog_spells_out_base_and_bonus(self):
        page = self.client.get("/store/").content.decode()
        self.assertRegex(page, r"<b>55</b> алм\.\s*<span[^>]*>\(50 \+ 5 бонус\)</span>")

    def test_pass_checkout_has_no_diamonds_but_packs_keep_them(self):
        Product.objects.create(code="weekly", kind="passes", base=220, bonus=0, price_kzt=728, max_qty=10)
        self.assertContains(self.checkout("weekly"), 'data-diamonds="" data-kind="passes"', count=1)
        self.assertContains(self.checkout("d55"), 'data-diamonds="55"', count=1)


class MiniAppOutsideTelegramTests(TestCase):
    """B6: no Telegram data -> a distinct code for the "open it from the bot" screen; a bad signature stays "session"."""

    def test_missing_header_is_no_telegram(self):
        response = self.client.get(reverse("store_miniapp_session"))
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["code"], "no_telegram")

    def test_bad_signature_is_still_session(self):
        response = self.client.get(reverse("store_miniapp_session"), HTTP_X_TELEGRAM_INIT_DATA="user=%7B%7D&hash=bad")
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["code"], "session")

    def test_page_ships_the_new_script_version(self):
        self.assertContains(self.client.get(reverse("store_miniapp")), "miniapp.js?v=6")
