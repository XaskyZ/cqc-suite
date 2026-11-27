# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
import re
from pathlib import Path
from unittest import mock

from django.contrib.admin.models import LogEntry
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import TestCase

from arena.models import TelegramIdentity
from store import bot, services
from store.models import Order, Product, StoreSettings

S = Order.Status
U = get_user_model()


class FakeClient:
    def __init__(self):
        self.calls = []

    def call(self, method, **payload):
        self.calls.append((method, payload))


class SecurityTests(TestCase):
    def setUp(self):
        self.plain = U.objects.create(username="plain", is_staff=True)
        self.op = U.objects.create(username="op", is_staff=True)
        self.op.groups.add(Group.objects.get_or_create(name="store_operator")[0])
        self.su = U.objects.create(username="su", is_staff=True, is_superuser=True); __import__("store.access", fromlist=["x"]).operator_group().user_set.add(self.su)
        self.product = Product.objects.create(code="d86", base=86, price_kzt=589)
        StoreSettings.objects.update_or_create(pk=StoreSettings.load().pk, defaults={"public_enabled": True})

    def test_plain_staff_denied_operator_allowed(self):
        self.client.force_login(self.plain)
        self.assertEqual(self.client.get("/store/admin/orders/").status_code, 403)
        self.client.force_login(self.op)
        self.assertEqual(self.client.get("/store/admin/orders/").status_code, 200)

    def test_settings_operator_cannot_change_critical_fields(self):
        self.client.force_login(self.op)
        self.client.post("/store/admin/settings/", {"support_contact": "x", "kaspi_url": "https://pay.kaspi.kz/a", "order_ttl_minutes": "99"})
        obj = StoreSettings.load()
        self.assertNotEqual(obj.kaspi_url, "https://pay.kaspi.kz/a")
        self.assertNotEqual(obj.order_ttl_minutes, 99)

    def test_settings_superuser_logged_and_operator_toggle(self):
        self.client.force_login(self.su)
        self.client.post("/store/admin/settings/", {"support_contact": "x", "kaspi_url": "", "supplier_url": "https://www.smile.one/x", "order_ttl_minutes": "45"})
        self.assertTrue(LogEntry.objects.filter(user=self.su, change_message__contains="order_ttl_minutes").exists())
        self.client.post(f"/store/admin/settings/operator/{self.plain.pk}/")
        self.assertTrue(self.plain.groups.filter(name="store_operator").exists())
        self.client.post(f"/store/admin/settings/operator/{self.plain.pk}/")
        self.assertFalse(self.plain.groups.filter(name="store_operator").exists())

    def _manual(self, **extra):
        data = {"product": self.product.pk, "quantity": "1", "game_id": "5", "zone_id": "6", "reason": "приз"}
        data.update(extra)
        return self.client.post("/store/admin/orders/manual/", data)

    def test_manual_unpaid_superuser_only(self):
        # W2-2: «Без оплаты» is open to operators (reason is required); «Уже выдано» stays superuser-only
        self.client.force_login(self.op)
        self._manual(already_issued="1")
        self.assertFalse(Order.objects.exists())
        self._manual(no_payment="1")
        self.assertEqual(Order.objects.get().status, S.PAID)
        with mock.patch("arena.telegram.TelegramClient") as tc:
            self._manual()
        o = Order.objects.get(status=S.AWAITING_PAYMENT)
        self.assertEqual(o.channel, "admin")
        self.assertTrue(tc.called)
        self.client.force_login(self.su)
        self._manual(no_payment="1")
        self.assertTrue(Order.objects.filter(status=S.PAID).exists())

    def test_staff_paid_requires_reference_or_note(self):
        buyer = U.objects.create(username="buyer")
        o = services.create_order(user=buyer, product=self.product, quantity=1, game_id="5", zone_id="6")
        self.client.force_login(self.op)
        self.client.post(f"/store/admin/orders/{o.pk}/action/", {"to": "paid"})
        o.refresh_from_db()
        self.assertEqual(o.status, S.AWAITING_PAYMENT)
        # W2-2 (revises A1.2): an operator may mark an unpaid order as paid with a reason ("Без оплаты: ...")
        self.client.post(f"/store/admin/orders/{o.pk}/action/", {"to": "paid", "note": "Без оплаты: подарок"})
        o.refresh_from_db()
        self.assertEqual(o.status, S.PAID)


class BotSecurityTests(TestCase):
    def setUp(self):
        self.op = U.objects.create(username="op", is_staff=True)
        self.op.groups.add(Group.objects.get_or_create(name="store_operator")[0])
        self.plain = U.objects.create(username="plain", is_staff=True)
        StoreSettings.objects.update_or_create(pk=StoreSettings.load().pk, defaults={"public_enabled": True})
        self.buyer = U.objects.create(username="buyer")
        TelegramIdentity.objects.create(user=self.op, telegram_id=111)
        TelegramIdentity.objects.create(user=self.plain, telegram_id=333)
        self.product = Product.objects.create(code="d86", base=86, price_kzt=589)
        self.order = services.create_order(user=self.buyer, product=self.product, quantity=1, game_id="5", zone_id="6")
        services.transition(self.order, S.PAYMENT_REVIEW, actor=self.buyer, role="customer", payment_reference="K1")
        self.order.refresh_from_db()
        self.c = FakeClient()

    def cb(self, uid, data):
        return {"callback_query": {"id": "1", "data": data, "from": {"id": uid, "username": "opname"},
                                   "message": {"message_id": 7, "chat": {"id": uid}, "text": "card"}}}

    def test_plain_staff_ignored(self):
        self.assertFalse(bot.handle_update({"message": {"from": {"id": 333}, "chat": {"id": 333}, "text": "/queue"}}, self.c))

    def test_pay_with_stamp_edits_message(self):
        data = f"st:pay:{self.order.pk}:{int(self.order.payment_submitted_at.timestamp())}"
        self.assertLessEqual(len(data.encode()), 64)
        self.assertTrue(bot.handle_update(self.cb(111, data), self.c))
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, S.PAID)
        edit = [c for c in self.c.calls if c[0] == "editMessageText"][0][1]
        self.assertIn("оплата подтверждена — @opname", edit["text"])
        # second press: friendly answer, buttons stripped
        self.c.calls.clear()
        bot.handle_update(self.cb(111, data), self.c)
        self.assertEqual([c[0] for c in self.c.calls], ["answerCallbackQuery", "editMessageReplyMarkup"])

    def test_stale_stamp_rejected(self):
        bot.handle_update(self.cb(111, f"st:pay:{self.order.pk}:1"), self.c)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, S.PAYMENT_REVIEW)

    def test_queue_single_message(self):
        Order.objects.filter(pk=self.order.pk).update(status=S.PAID)
        bot.handle_update({"message": {"from": {"id": 111}, "chat": {"id": 111}, "text": "/queue"}}, self.c)
        self.assertEqual(len(self.c.calls), 1)

    def test_commands_disjoint_from_cashier(self):
        src = (Path(__file__).resolve().parents[2] / "arena" / "telegram.py").read_text(encoding="utf-8")
        cashier = set(re.findall(r'"(/[a-z_]+)"', src))
        self.assertTrue(cashier)
        self.assertFalse(cashier & bot.COMMANDS)
