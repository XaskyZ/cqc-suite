# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
from io import StringIO
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone

from arena.models import TelegramIdentity
from store import bot, notify, services
from store.models import Order, Product

S = Order.Status


class FakeClient:
    def __init__(self):
        self.calls = []

    def call(self, method, **payload):
        self.calls.append((method, payload))


class BotTests(TestCase):
    def setUp(self):
        U = get_user_model()
        self.staff = U.objects.create(username="adm", is_staff=True)
        self.staff.groups.add(__import__("django.contrib.auth.models", fromlist=["Group"]).Group.objects.get_or_create(name="store_operator")[0])
        self.buyer = U.objects.create(username="buyer")
        TelegramIdentity.objects.create(user=self.staff, telegram_id=111)
        TelegramIdentity.objects.create(user=self.buyer, telegram_id=222)
        self.product = Product.objects.create(code="d86", base=86, price_kzt=589)
        self.order = services.create_order(user=self.staff, product=self.product, quantity=1, game_id="5", zone_id="6")
        self.client_ = FakeClient()

    def msg(self, uid, text):
        return {"message": {"from": {"id": uid}, "chat": {"id": uid}, "text": text}}

    def test_shop_staff(self):
        self.assertTrue(bot.handle_update(self.msg(111, "/shop"), self.client_))
        kb = self.client_.calls[0][1]["reply_markup"]["inline_keyboard"]
        self.assertIn("web_app", kb[0][0])

    def test_non_staff_and_unrelated_ignored(self):
        self.assertFalse(bot.handle_update(self.msg(222, "/shop"), self.client_))
        self.assertFalse(bot.handle_update(self.msg(111, "/pending"), self.client_))
        self.assertFalse(bot.handle_update({"callback_query": {"id": "1", "data": "pay:1", "from": {"id": 111}}}, self.client_))
        self.assertEqual(self.client_.calls, [])

    def test_pay_callback(self):
        Order.objects.filter(pk=self.order.pk).update(user=self.buyer)
        services.transition(self.order, S.PAYMENT_REVIEW, actor=self.buyer, role="customer", payment_reference="K1")
        self.order.refresh_from_db()
        stamp = int(self.order.payment_submitted_at.timestamp())
        q = {"callback_query": {"id": "9", "data": f"st:pay:{self.order.pk}:{stamp}", "from": {"id": 111}}}
        self.assertTrue(bot.handle_update(q, self.client_))
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, S.PAID)
        self.assertEqual(self.client_.calls[-1][0], "answerCallbackQuery")

    @override_settings(DEMO_MODE=False, TELEGRAM_BOT_TOKEN="x")
    def test_notify(self):
        Order.objects.filter(pk=self.order.pk).update(user=self.buyer, status=S.PAID)
        c = FakeClient()
        notify.order_changed(self.order.pk, S.PAYMENT_REVIEW, S.PAID, client=c)
        self.assertEqual(sorted(p["chat_id"] for _, p in c.calls), [111, 222])

    @override_settings(DEMO_MODE=True, TELEGRAM_BOT_TOKEN="x")
    def test_notify_demo_silent(self):
        c = FakeClient()
        notify.order_changed(self.order.pk, S.AWAITING_PAYMENT, S.PAID, client=c)
        self.assertEqual(c.calls, [])

    def test_dry_run(self):
        out = StringIO()
        with mock.patch("store.management.commands.store_setup_bot.make_client", side_effect=AssertionError):
            call_command("store_setup_bot", "--dry-run", stdout=out)
        self.assertIn("chat_id=111", out.getvalue())
        self.assertIn("web_app", out.getvalue())


class ManualDeskTests(TestCase):
    """Fully manual desk: the operator checks Kaspi, then tops up the ID by hand, all from Telegram."""
    def setUp(self):
        from django.contrib.auth.models import Group
        U = get_user_model()
        self.op = U.objects.create(username="op-manual", is_staff=True)
        self.op.groups.add(Group.objects.get_or_create(name="store_operator")[0])
        self.organizer = U.objects.create(username="org-manual", is_staff=True)
        self.buyer = U.objects.create(username="buyer-manual")
        TelegramIdentity.objects.create(user=self.op, telegram_id=301)
        TelegramIdentity.objects.create(user=self.organizer, telegram_id=302)
        TelegramIdentity.objects.create(user=self.buyer, telegram_id=303)
        product = Product.objects.create(code="d172", base=172, price_kzt=1100)
        self.order = services.create_order(user=self.op, product=product, quantity=1, game_id="543727636", zone_id="8178")
        Order.objects.filter(pk=self.order.pk).update(user=self.buyer)  # the shop is closed to non-staff during preview
        services.transition(self.order, S.PAYMENT_REVIEW, actor=self.buyer, role="customer", payment_reference="KASPI-77")
        self.order.refresh_from_db()
        self.c = FakeClient()

    def cb(self, data):
        return {"callback_query": {"id": "1", "data": data, "from": {"id": 301}, "message": {"message_id": 5, "chat": {"id": 301}, "text": "x"}}}

    @override_settings(DEMO_MODE=False, TELEGRAM_BOT_TOKEN="x")
    def test_operator_gets_kaspi_check_then_topup_card(self):
        notify.order_changed(self.order.pk, S.AWAITING_PAYMENT, S.PAYMENT_REVIEW, client=self.c)
        staff_msgs = [p for _, p in self.c.calls if p["chat_id"] in (301, 302)]
        self.assertEqual([p["chat_id"] for p in staff_msgs], [301])  # organizers outside the shop are not disturbed
        self.assertIn("<code>KASPI-77</code>", staff_msgs[0]["text"])
        self.assertIn("1100 ₸", staff_msgs[0]["text"])
        Order.objects.filter(pk=self.order.pk).update(status=S.PAID)
        self.c.calls.clear()
        notify.order_changed(self.order.pk, S.PAYMENT_REVIEW, S.PAID, client=self.c)
        card = next(p for _, p in self.c.calls if p["chat_id"] == 301)
        self.assertIn("<code>543727636</code>", card["text"])
        self.assertIn("<code>8178</code>", card["text"])
        self.assertEqual(card["reply_markup"]["inline_keyboard"][0][0]["text"], "✅ Пополнил")

    def test_desk_card_matches_by_amount_and_time(self):
        start = timezone.localtime(self.order.created_at).strftime("%H:%M")
        text = notify.desk_text(self.order, S.PAYMENT_REVIEW)
        self.assertIn("Время платежа:", text)
        self.assertIn(start, text)
        self.assertNotIn("Рядом по времени", text)
        twin = Order.objects.get(pk=self.order.pk)
        twin.pk, twin.number, twin.payment_reference = None, twin.number + 1, ""
        twin._state.adding = True
        twin.save()
        text = notify.desk_text(self.order, S.PAYMENT_REVIEW)
        self.assertIn("⚠️ Рядом по времени ещё 1 заказ(а) на ту же сумму: " + twin.code, text)
        Order.objects.filter(pk=self.order.pk).update(payment_reference="")
        self.order.refresh_from_db()
        self.assertNotIn("квитанции", notify.desk_text(self.order, S.PAYMENT_REVIEW))

    def test_confirm_then_mark_topped_up(self):
        stamp = int(self.order.payment_submitted_at.timestamp())
        bot.handle_update(self.cb(f"st:pay:{self.order.pk}:{stamp}"), self.c)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, S.PAID)
        bot.handle_update(self.cb(f"st:give:{self.order.pk}"), self.c)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, S.DELIVERED)
        self.assertTrue(self.order.manual)
        self.assertEqual(self.order.delivered_by, self.op)

    def test_reject_sends_order_back_for_payment(self):
        stamp = int(self.order.payment_submitted_at.timestamp())
        bot.handle_update(self.cb(f"st:rej:{self.order.pk}:{stamp}"), self.c)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, S.AWAITING_PAYMENT)
        bot.handle_update(self.cb(f"st:rej:{self.order.pk}:{stamp}"), self.c)  # stale button: nothing happens
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, S.AWAITING_PAYMENT)
