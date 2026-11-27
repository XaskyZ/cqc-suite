# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
import json
import time
from datetime import timedelta
from unittest import mock

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from arena.models import TelegramIdentity
from store import miniapp
from store.models import Order, OrderEvent, Product, StoreSettings
from store.tests.test_miniapp import TOKEN, init_data

S = Order.Status


class WebCustomerTests(TestCase):
    def setUp(self):
        U = get_user_model()
        self.staff = U.objects.create(username="admin", is_staff=True)
        self.staff.groups.add(Group.objects.get_or_create(name="store_operator")[0])
        self.buyer = U.objects.create(username="buyer")
        StoreSettings.objects.update_or_create(pk=1, defaults={"public_enabled": True, "support_contact": "@help",
                                                               "refund_policy": "Возврат по запросу"})
        self.product = Product.objects.create(code="d86", base=78, bonus=8, price_kzt=589, max_qty=3)
        self.client.force_login(self.buyer)

    def order(self, **kw):
        d = dict(number=1, user=self.buyer, product=self.product, unit_price_kzt=589, amount_kzt=589, game_id="1", zone_id="2",
                 expires_at=timezone.now() + timedelta(minutes=10))
        d.update(kw)
        return Order.objects.create(**d)

    def test_client_token_dedupe(self):
        url = reverse("store_checkout")
        self.client.get(url, {"product": "d86"})
        tok = self.client.session["store_form_tokens"][-1]
        data = {"product": "d86", "step": "create", "token": tok, "game_id": "123456789", "zone_id": "1234",
                "quantity": "1", "confirmed": "1", "nickname": "Evil"}
        self.client.post(url, data)
        s = self.client.session
        s["store_token_orders"] = {}
        s.save()
        self.client.post(url, data)
        self.assertEqual(Order.objects.count(), 1)
        order = Order.objects.get()
        self.assertEqual(order.client_token, tok)
        self.assertEqual(order.nickname, "")  # client-posted nickname ignored

    def test_repeat_prefill(self):
        r = self.client.get(reverse("store_checkout"), {"product": "d86", "game_id": "555", "zone_id": "77", "quantity": "3"})
        self.assertContains(r, 'value="555"')
        self.assertContains(r, 'value="77"')
        self.assertContains(r, '<option value="3" selected>')
        self.assertContains(r, "Возврат по запросу")

    def test_staff_cannot_submit_reference(self):
        o = self.order()
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get(reverse("store_order_pay", args=[o.id])).status_code, 200)
        r = self.client.post(reverse("store_order_pay", args=[o.id]), {"payment_reference": "X1"})
        self.assertEqual(r.status_code, 403)
        o.refresh_from_db()
        self.assertEqual(o.status, S.AWAITING_PAYMENT)

    def test_pay_redirects_when_not_awaiting_and_shows_reject_reason(self):
        o = self.order(status=S.PAYMENT_REVIEW)
        self.assertRedirects(self.client.get(reverse("store_order_pay", args=[o.id])), reverse("store_order_detail", args=[o.id]))
        o2 = self.order(number=2)
        OrderEvent.objects.create(order=o2, action="status", from_status=S.PAYMENT_REVIEW, to_status=S.AWAITING_PAYMENT, note="Сумма не сходится")
        self.assertContains(self.client.get(reverse("store_order_pay", args=[o2.id])), "Сумма не сходится")

    def test_expired_late_payment_note(self):
        o = self.order(status=S.EXPIRED)
        self.assertContains(self.client.get(reverse("store_order_detail", args=[o.id])), "Уже оплатили?")
        self.client.post(reverse("store_order_late_payment", args=[o.id]), {"payment_reference": "KASPI777"})
        o.refresh_from_db()
        self.assertEqual(o.status, S.EXPIRED)
        self.assertTrue(OrderEvent.objects.filter(order=o, action="late_payment_note", note__contains="KASPI777").exists())

    def test_no_miniapp_nav_link(self):
        self.assertNotContains(self.client.get(reverse("store_home")), reverse("store_miniapp"))


@override_settings(TELEGRAM_BOT_TOKEN=TOKEN)
class MiniAppCustomerTests(TestCase):
    def setUp(self):
        U = get_user_model()
        self.user = U.objects.create(username="buyer")
        TelegramIdentity.objects.create(user=self.user, telegram_id=222)
        StoreSettings.objects.update_or_create(pk=1, defaults={"public_enabled": True})
        self.product = Product.objects.create(code="d86", base=78, bonus=8, price_kzt=589)

    def post(self, url, data):
        return self.client.post(url, json.dumps(data), content_type="application/json", HTTP_X_TELEGRAM_INIT_DATA=init_data(222))

    def create(self, **kw):
        d = {"product": self.product.pk, "quantity": 1, "game_id": "123", "zone_id": "45"}
        d.update(kw)
        return self.post(reverse("store_miniapp_order"), d)

    def test_max_age_one_hour(self):
        self.assertEqual(miniapp.MAX_AGE, 3600)
        old = init_data(222, auth_date=int(time.time()) - 7200)
        self.assertIsNone(miniapp.validate_init_data(old, TOKEN))

    def test_client_token_dedupe(self):
        r1 = self.create(client_token="abc")
        r2 = self.create(client_token="abc")
        self.assertEqual((r1.status_code, r2.status_code), (201, 200))
        self.assertEqual(r1.json()["order"]["id"], r2.json()["order"]["id"])
        self.assertEqual(Order.objects.count(), 1)

    def test_open_cap_and_rate_limit(self):
        for i in range(3):
            self.assertEqual(self.create(client_token=f"t{i}").status_code, 201)
        r = self.create(client_token="t9")
        self.assertEqual((r.status_code, r.json()["code"]), (400, "too_many_open"))
        Order.objects.update(status=S.CANCELLED)
        with mock.patch("arena.rate_limits.consume", return_value=(False, 5)):
            self.assertEqual(self.create(client_token="z").status_code, 429)

    def test_duplicate_reference_neutral(self):
        Order.objects.create(number=50, product=self.product, unit_price_kzt=1, amount_kzt=1, game_id="1", zone_id="2", payment_reference="DUP")
        o = self.create().json()["order"]
        r = self.post(reverse("store_miniapp_pay", args=[o["id"]]), {"reference": "DUP"})
        self.assertEqual(r.json()["error"], "Номер операции не принят, проверьте его.")

    def test_detail_and_cancel(self):
        o = self.create().json()["order"]
        d = self.client.get(reverse("store_miniapp_order_detail", args=[o["id"]]), HTTP_X_TELEGRAM_INIT_DATA=init_data(222)).json()
        self.assertEqual(d["order"]["events"][0]["status"], "awaiting")
        r = self.post(reverse("store_miniapp_cancel", args=[o["id"]]), {})
        self.assertEqual(r.json()["order"]["status"], "cancelled")

    def test_unknown_telegram_user_gets_an_account(self):
        r = self.client.get(reverse("store_miniapp_session"), HTTP_X_TELEGRAM_INIT_DATA=init_data(999))
        self.assertNotEqual(r.json().get("code"), "not_linked")
        self.assertTrue(TelegramIdentity.objects.filter(telegram_id=999).exists())
