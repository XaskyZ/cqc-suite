from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import TestCase

from arena.models import BotState, TelegramIdentity
from store import bot, loyalty, services
from store.models import Coupon, Order, Product, StoreAccount, StoreSettings, WalletEntry

S = Order.Status


class FakeClient:
    is_store_bot = False

    def __init__(self):
        self.calls = []

    def call(self, method, **payload):
        self.calls.append((method, payload))
        return {"message_id": 1}

    def sent(self):
        return [p for m, p in self.calls if m in ("sendMessage", "editMessageText")]

    def last(self):
        return self.sent()[-1]

    def alerts(self):
        return [p.get("text", "") for m, p in self.calls if m == "answerCallbackQuery"]


class StoreFakeClient(FakeClient):
    is_store_bot = True


class ShopTests(TestCase):
    def setUp(self):
        U = get_user_model()
        self.buyer = U.objects.create(username="buyer")
        self.staff = U.objects.create(username="adm", is_staff=True, is_superuser=True)
        self.staff.groups.add(Group.objects.get_or_create(name="store_operator")[0])
        TelegramIdentity.objects.create(user=self.buyer, telegram_id=222)
        TelegramIdentity.objects.create(user=self.staff, telegram_id=111)
        self.a = Product.objects.create(code="d86", base=78, bonus=8, price_kzt=589, max_qty=3)
        self.b = Product.objects.create(code="d172", base=156, bonus=16, price_kzt=1100, max_qty=3)
        StoreSettings.objects.update_or_create(pk=1, defaults={"public_enabled": True, "kaspi_url": "https://pay.kaspi.kz/x",
                                                               "support_contact": "@cqc_help"})
        self.c = StoreFakeClient()

    def msg(self, uid, text):
        return {"message": {"from": {"id": uid, "first_name": "Игрок"}, "chat": {"id": uid}, "text": text}}

    def cb(self, uid, data):
        return {"callback_query": {"id": "q", "data": data, "from": {"id": uid, "first_name": "Игрок"},
                                   "message": {"chat": {"id": uid}, "message_id": 5, "text": "x"}}}

    def send(self, update, client=None):
        return bot.handle_update(update, client or self.c)

    def buttons(self, payload=None):
        payload = payload or self.c.last()
        return [b for row in (payload.get("reply_markup") or {}).get("inline_keyboard", []) for b in row]

    def data(self, payload=None):
        return [b.get("callback_data") for b in self.buttons(payload) if b.get("callback_data")]

    def test_new_telegram_user_gets_account_and_menu_without_site_login(self):
        self.assertTrue(self.send(self.msg(999, "/start")))
        self.assertTrue(TelegramIdentity.objects.filter(telegram_id=999).exists())
        self.assertIn("sh:cat", self.data())
        self.assertTrue(any("web_app" in b for b in self.buttons()))

    def test_closed_store(self):
        StoreSettings.objects.filter(pk=1).update(public_enabled=False)
        self.send(self.msg(999, "/start"))
        self.assertIn("закрыт", self.c.last()["text"])
        self.send(self.msg(111, "/start"))  # store team still sees it
        self.assertIn("sh:cat", self.data())

    def test_cart_checkout_pay_reference_full_flow(self):
        self.send(self.cb(222, "sh:cat"))
        self.assertIn(f"sh:a:{self.a.pk}", self.data())
        self.assertIn("589₸", str(self.buttons()))  # price on the button
        self.send(self.cb(222, f"sh:a:{self.a.pk}"))
        self.send(self.cb(222, f"sh:a:{self.a.pk}"))
        self.send(self.cb(222, f"sh:a:{self.b.pk}"))
        self.assertIn("2278", str(self.buttons()))  # running total on «Оформить»
        self.send(self.cb(222, "sh:go"))
        self.assertIn("Game ID", self.c.last()["text"])
        self.send(self.msg(222, "123456789 (1234)"))  # just typed, no reply-to
        self.assertIn("К оплате: 2278", self.c.last()["text"])
        self.send(self.cb(222, "sh:ok"))
        order = Order.objects.get(user=self.buyer)
        self.assertEqual((order.amount_kzt, order.quantity, order.channel), (2278, 3, Order.Channel.BOT))
        self.assertEqual(len(order.lines()), 2)
        self.assertTrue(any(b.get("url") == "https://pay.kaspi.kz/x" for b in self.buttons()))
        self.assertTrue(StoreAccount.objects.filter(user=self.buyer, game_id="123456789").exists())
        self.send(self.cb(222, f"sh:pd:{order.pk.hex}"))  # «I paid»: straight to review, no receipt number asked
        order.refresh_from_db()
        self.assertEqual((order.status, order.payment_reference), (S.PAYMENT_REVIEW, ""))
        self.assertIsNotNone(order.payment_submitted_at)
        self.assertIn("по сумме и времени", self.c.last()["text"])

    def test_bad_account_reasks(self):
        self.send(self.cb(222, f"sh:a:{self.a.pk}"))
        self.send(self.cb(222, "sh:go"))
        self.send(self.msg(222, "hello"))
        self.assertIn("❗", self.c.last()["text"])
        self.assertFalse(Order.objects.exists())

    def test_max_qty_and_cart_edit(self):
        for _ in range(4):
            self.send(self.cb(222, f"sh:a:{self.a.pk}"))
        self.assertTrue(any("3" in a for a in self.c.alerts()))
        self.send(self.cb(222, f"sh:rm:{self.a.pk}"))
        self.send(self.cb(222, "sh:rs"))
        self.assertNotIn("sh:go", self.data())

    def test_saved_account_and_reorder(self):
        StoreAccount.objects.create(user=self.buyer, game_id="555", zone_id="77", nickname="Yotta")
        self.send(self.cb(222, f"sh:a:{self.b.pk}"))
        self.send(self.cb(222, "sh:go"))
        acc = [d for d in self.data() if d.startswith("sh:acc:")]
        self.assertEqual(len(acc), 1)
        self.send(self.cb(222, acc[0]))
        self.send(self.cb(222, "sh:ok"))
        first = Order.objects.get(user=self.buyer)
        self.send(self.cb(222, f"sh:o:{first.pk.hex}"))
        self.assertIn(f"sh:re:{first.pk.hex}", self.data())
        self.assertTrue(any("t.me/cqc_help?text=" in (b.get("url") or "") for b in self.buttons()))
        self.send(self.cb(222, f"sh:re:{first.pk.hex}"))
        self.assertIn("555", self.c.last()["text"])
        self.send(self.cb(222, "sh:ok"))
        self.assertEqual(Order.objects.filter(user=self.buyer).count(), 2)

    def test_wallet_toggle_and_full_wallet_order(self):
        loyalty.credit(self.buyer, 5000, WalletEntry.Kind.PRIZE)
        self.send(self.cb(222, f"sh:a:{self.a.pk}"))
        self.send(self.cb(222, "sh:go"))
        self.send(self.msg(222, "123 (45)"))
        self.assertIn("С кошелька: −589", self.c.last()["text"])
        self.send(self.cb(222, "sh:w"))  # off
        self.assertNotIn("С кошелька", self.c.last()["text"])
        self.send(self.cb(222, "sh:w"))  # on again
        self.send(self.cb(222, "sh:ok"))
        order = Order.objects.get(user=self.buyer)
        self.assertEqual((order.status, order.amount_kzt), (S.PAID, 0))
        self.assertIn("кошелька", self.c.last()["text"])

    def test_referral_start_coupon_applied(self):
        self.send(self.msg(777, f"/start ref_{self.buyer.pk}"))
        friend = TelegramIdentity.objects.get(telegram_id=777).user
        self.assertEqual(loyalty.profile(friend).referred_by_id, self.buyer.pk)
        self.send(self.cb(777, f"sh:a:{self.b.pk}"))
        self.send(self.cb(777, "sh:go"))
        self.send(self.msg(777, "123 (45)"))
        self.assertIn("Скидка 3%", self.c.last()["text"])
        self.send(self.cb(777, "sh:ok"))
        self.assertEqual(Order.objects.get(user=friend).discount_kzt, 33)
        self.assertTrue(Coupon.objects.filter(user=friend, order__isnull=False).exists())

    def test_existing_user_start_ref_is_ignored(self):
        self.send(self.msg(222, f"/start ref_{self.staff.pk}"))
        self.assertIsNone(loyalty.profile(self.buyer).referred_by_id)

    def test_screens_render(self):
        for data in ("sh:home", "sh:pr", "sh:wl", "sh:bn", "sh:top", "sh:ab", "sh:my"):
            self.send(self.cb(222, data))
            self.assertTrue(self.c.last()["text"])
        self.assertIn("ref_", str(self.c.sent()[3]))  # referral link on the bonus screen

    def test_language_switch(self):
        self.send(self.cb(222, "sh:lang"))
        self.assertEqual(loyalty.profile(self.buyer).lang, "kk")
        self.assertIn("Алмаз сатып алу", str(self.buttons()))
        self.send(self.cb(222, "sh:lang"))
        self.assertEqual(loyalty.profile(self.buyer).lang, "ru")

    def test_myorders_and_cancel_returns_coupon(self):
        Coupon.objects.create(user=self.buyer, percent=5, source="tier:t:1")
        order = services.create_order(user=self.buyer, items=[(self.a, 1)], game_id="1", zone_id="2", channel=Order.Channel.BOT)
        self.send(self.msg(222, "/myorders"))
        self.assertIn(f"sh:o:{order.pk.hex}", self.data())
        self.send(self.cb(222, f"sh:cx:{order.pk.hex}"))
        order.refresh_from_db()
        self.assertEqual(order.status, S.CANCELLED)
        self.assertIsNotNone(loyalty.best_coupon(self.buyer))

    def test_tournament_bot_keeps_its_start_and_free_text(self):
        plain = FakeClient()
        self.assertFalse(self.send(self.msg(222, "/start"), plain))
        self.assertFalse(self.send(self.msg(222, "привет"), plain))
        self.assertTrue(self.send(self.msg(222, "/start shop"), plain))
        self.assertFalse(TelegramIdentity.objects.filter(telegram_id=4242).exists())
        self.assertFalse(self.send(self.msg(4242, "просто текст"), plain))
        self.assertFalse(TelegramIdentity.objects.filter(telegram_id=4242).exists())

    def test_merged_bot_routes_referral_start_to_shop(self):
        plain = FakeClient()
        self.assertTrue(self.send(self.msg(778, f"/start ref_{self.buyer.pk}"), plain))
        friend = TelegramIdentity.objects.get(telegram_id=778).user
        self.assertEqual(loyalty.profile(friend).referred_by_id, self.buyer.pk)
        self.assertFalse(self.send(self.msg(222, "/start login_abc"), plain))

    def test_old_buttons_answer_outdated(self):
        self.send(self.cb(222, "sh:p:1"))
        self.assertTrue(any("/start" in a for a in self.c.alerts()))

    def test_session_is_per_user(self):
        self.send(self.cb(222, f"sh:a:{self.a.pk}"))
        self.assertTrue(BotState.objects.filter(key="shop:222").exists())
        self.send(self.cb(111, "sh:cat"))
        self.assertNotIn("sh:go", self.data())
