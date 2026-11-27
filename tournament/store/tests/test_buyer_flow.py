# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
"""First-time buyer path on the site, in the bot and in the Mini App: what the buyer is told and when."""
import json
from datetime import timedelta
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from arena.models import TelegramIdentity
from store import bot, buyer, services
from store.models import Order, OrderEvent, Product, StoreSettings
from store.tests.test_bot_shop import FakeClient
from store.tests.test_miniapp import TOKEN, init_data

S = Order.Status
LONG = ("Удвоение работает один раз на аккаунт. Если бонус за первую покупку этого уровня уже использован, "
        "вместо ста алмазов придёт обычный пакет на пятьдесят пять алмазов. КОНЕЦ-ОПИСАНИЯ")


class Base(TestCase):
    def setUp(self):
        self.buyer = get_user_model().objects.create(username="buyer")
        TelegramIdentity.objects.create(user=self.buyer, telegram_id=222)
        self.cfg = StoreSettings.load()
        StoreSettings.objects.filter(pk=1).update(public_enabled=True, kaspi_url="https://pay.kaspi.kz/x")
        self.plain = Product.objects.create(code="d86", base=78, bonus=8, price_kzt=589, max_qty=3)
        self.double = Product.objects.create(code="b100", kind="bonus", base=50, bonus=50, price_kzt=374, max_qty=1,
                                             tag="только первая покупка", detail=LONG)
        self.client.force_login(self.buyer)

    def order(self, product=None, **kw):
        product = product or self.plain
        d = dict(number=Order.objects.count() + 1, user=self.buyer, product=product, unit_price_kzt=product.price_kzt,
                 amount_kzt=product.price_kzt, game_id="123456789", zone_id="1234",
                 expires_at=timezone.now() + timedelta(minutes=10))
        d.update(kw)
        return Order.objects.create(**d)


class SiteTests(Base):
    def test_catalog_shows_whole_description(self):
        r = self.client.get(reverse("store_home"))
        self.assertContains(r, "КОНЕЦ-ОПИСАНИЯ")
        self.assertNotContains(r, "уточняются у поддержки")
        self.assertContains(r, buyer.BONUS_NOTE)

    def test_no_placeholders_when_settings_empty(self):
        StoreSettings.objects.filter(pk=1).update(delivery_eta_text="", refund_policy="", support_contact="", kaspi_url="")
        o = self.order()
        for url in (reverse("store_home"), reverse("store_checkout") + "?product=d86", reverse("store_order_pay", args=[o.id])):
            r = self.client.get(url)
            self.assertNotContains(r, "Уточняется")
            self.assertNotContains(r, "store-trust")
            self.assertNotContains(r, "не настроено")
        StoreSettings.objects.filter(pk=1).update(support_contact="@cqc_help")
        r = self.client.get(reverse("store_home"))
        self.assertContains(r, "@cqc_help")
        self.assertNotContains(r, "Возврат")

    def test_double_pack_warning_follows_the_buyer(self):
        url = reverse("store_checkout")
        r = self.client.get(url, {"product": "b100"})
        for text in ("КОНЕЦ-ОПИСАНИЯ", buyer.BONUS_NOTE, "аватар"):
            self.assertContains(r, text)
        r = self.client.post(url, {"product": "b100", "game_id": "123456789", "zone_id": "1234", "quantity": "1"})
        self.assertContains(r, buyer.BONUS_NOTE)
        self.assertContains(r, "условие первой покупки понятно")
        self.assertContains(r, buyer.NICK_UNCHECKED)
        self.assertContains(r, "game_id=123456789&amp;zone_id=1234")  # "back" keeps what was typed
        o = self.order(self.double)
        self.assertContains(self.client.get(reverse("store_order_pay", args=[o.id])), buyer.BONUS_NOTE)
        self.assertNotContains(self.client.get(url, {"product": "d86"}), buyer.BONUS_NOTE)

    def test_pay_page_explains_receipt_number_and_cashbox_name(self):
        r = self.client.get(reverse("store_order_pay", args=[self.order().id]))
        for text in ("№ квитанции", "Участие в турнире", "ровно 589 ₸"):
            self.assertContains(r, text)

    def test_overdue_order_expires_on_view_and_late_form_works(self):
        o = self.order(expires_at=timezone.now() - timedelta(minutes=1))
        r = self.client.get(reverse("store_order_pay", args=[o.id]))
        self.assertRedirects(r, reverse("store_order_detail", args=[o.id]))
        o.refresh_from_db()
        self.assertEqual(o.status, S.EXPIRED)
        r = self.client.get(reverse("store_order_detail", args=[o.id]))
        self.assertContains(r, "Уже оплатили?")
        self.assertContains(r, "Время на оплату истекло")
        o2 = self.order(expires_at=timezone.now() - timedelta(minutes=1))  # straight to the late form
        self.client.post(reverse("store_order_late_payment", args=[o2.id]), {"payment_reference": "QR777"})
        self.assertTrue(OrderEvent.objects.filter(order=o2, action="late_payment_note", note__contains="QR777").exists())
        self.assertFalse(Order.objects.filter(user=self.buyer, status=S.AWAITING_PAYMENT).exists())

    def test_order_page_says_what_happens_next(self):
        o = self.order()
        r = self.client.post(reverse("store_order_pay", args=[o.id]), {"payment_reference": "QR1"}, follow=True)
        self.assertContains(r, "Что дальше")
        self.assertContains(r, "Оператор проверяет оплату")
        self.assertContains(r, "QR1")  # a receipt number is still accepted when the buyer gives one
        self.assertContains(r, "оператор найдёт её в Kaspi по сумме и времени", count=1)  # flash message is not printed twice
        Order.objects.filter(pk=o.pk).update(status=S.PAID)
        r = self.client.get(reverse("store_order_detail", args=[o.id]))
        self.assertContains(r, "123456789 (1234)")
        self.assertContains(r, self.cfg.delivery_eta_text)

    def test_pack_taken_off_sale(self):
        o = self.order()
        Product.objects.filter(pk=self.plain.pk).update(active=False)
        r = self.client.get(reverse("store_checkout"), {"product": "d86"}, follow=True)
        self.assertRedirects(r, reverse("store_home"))
        self.assertContains(r, "сейчас не продаётся")
        r = self.client.post(reverse("store_order_repeat", args=[o.id]))
        self.assertRedirects(r, reverse("store_home"))
        r = self.client.post(reverse("store_checkout"), {"product": "d86", "step": "create", "game_id": "1", "zone_id": "2",
                                                         "quantity": "1", "confirmed": "1"})
        self.assertEqual(Order.objects.count(), 1)


class BotTests(Base):
    def setUp(self):
        super().setUp()
        self.c = FakeClient()

    def msg(self, text):
        return {"message": {"from": {"id": 222}, "chat": {"id": 222}, "text": text}}

    def checkout(self, product):
        bot.handle_update(self.cb(f"sh:a:{product.pk}"), self.c)
        bot.handle_update(self.cb("sh:go"), self.c)
        return self.c.sent()[-1]

    def cb(self, data):
        return {"callback_query": {"id": "q", "data": data, "from": {"id": 222},
                                   "message": {"chat": {"id": 222}, "message_id": 5, "text": "x"}}}

    def test_double_pack_path(self):
        prompt = self.checkout(self.double)
        self.assertIn("аватар", prompt["text"])  # where to find the ID
        bot.handle_update(self.msg("123456789 (1234)"), self.c)
        summary = self.c.sent()[-1]
        self.assertIn(buyer.BONUS_NOTE, summary["text"])
        self.assertIn("Ник проверить не удалось", summary["text"])
        bot.handle_update(self.cb("sh:ok"), self.c)
        created = self.c.sent()[-1]["text"]
        for text in ("Участие в турнире", "ровно 374 ₸"):
            self.assertIn(text, created)
        order = Order.objects.get()
        bot.handle_update(self.cb(f"sh:pd:{order.pk.hex}"), self.c)
        self.assertIn("найдёт её в Kaspi по сумме и времени", self.c.sent()[-1]["text"])
        bot.handle_update(self.cb(f"sh:o:{order.pk.hex}"), self.c)
        self.assertIn("Оператор проверяет оплату", self.c.sent()[-1]["text"])

    def test_unknown_account_is_refused_like_on_the_site(self):
        self.checkout(self.plain)
        with mock.patch("store.fulfilment.verify_account", side_effect=ValidationError("Аккаунт не найден, проверьте ID и Zone ID")):
            bot.handle_update(self.msg("123456789 (1234)"), self.c)
        texts = [p["text"] for p in self.c.sent()]
        self.assertIn("❗️ Аккаунт не найден, проверьте ID и Zone ID", texts)
        self.assertNotIn("Проверьте заказ", " ".join(texts))
        with mock.patch("store.fulfilment.verify_account", return_value="Nick77"):
            bot.handle_update(self.msg("123456789 (1234)"), self.c)
        self.assertIn("Ник: <b>Nick77</b> — это ваш аккаунт?", self.c.sent()[-1]["text"])

    def test_duplicate_reference_is_neutral(self):
        other = self.order(payment_reference="DUP", status=S.PAYMENT_REVIEW)
        mine = self.order()
        r = self.client.post(reverse("store_order_pay", args=[mine.id]), {"payment_reference": "DUP"}, follow=True)
        self.assertContains(r, "Номер операции не принят")
        self.assertNotContains(r, "уже использован")
        self.assertEqual(other.payment_reference, "DUP")
        mine.refresh_from_db()
        self.assertEqual(mine.status, S.AWAITING_PAYMENT)

    def test_overdue_order_is_not_offered_for_payment(self):
        o = self.order(expires_at=timezone.now() - timedelta(minutes=1))
        bot.handle_update(self.cb(f"sh:o:{o.pk.hex}"), self.c)
        shown = self.c.sent()[-1]
        self.assertIn("Время на оплату истекло", shown["text"])
        self.assertNotIn("sh:pd", str(shown["reply_markup"]))
        o.refresh_from_db()
        self.assertEqual(o.status, S.EXPIRED)


@override_settings(TELEGRAM_BOT_TOKEN=TOKEN)
class MiniAppTests(Base):
    def api(self, name, data=None, args=()):
        kw = {"HTTP_X_TELEGRAM_INIT_DATA": init_data(222)}
        if data is None:
            return self.client.get(reverse(name, args=args), **kw)
        return self.client.post(reverse(name, args=args), json.dumps(data), content_type="application/json", **kw)

    def test_catalog_and_session_carry_buyer_texts(self):
        items = {p["code"]: p for p in self.api("store_miniapp_catalog").json()["products"]}
        self.assertEqual(items["b100"]["bonus_note"], buyer.BONUS_NOTE)
        self.assertEqual(items["b100"]["detail"], LONG)
        self.assertEqual(items["d86"]["bonus_note"], "")
        self.assertIn("аватар", self.api("store_miniapp_session").json()["id_help"])

    def test_recipient_check_before_confirmation(self):
        body = {"product": self.plain.pk, "game_id": "123456789 (1234)", "zone_id": ""}
        with mock.patch("store.fulfilment.verify_account", return_value="Nick77"):
            r = self.api("store_miniapp_check", body)
        self.assertEqual(r.json(), {"ok": True, "game_id": "123456789", "zone_id": "1234", "nickname": "Nick77"})
        with mock.patch("store.fulfilment.verify_account", side_effect=ValidationError("Аккаунт не найден, проверьте ID и Zone ID")):
            r = self.api("store_miniapp_check", body)
        self.assertEqual((r.status_code, r.json()["code"]), (400, "account_not_found"))
        self.assertEqual(self.api("store_miniapp_check", dict(body, game_id="abc")).status_code, 400)
        Product.objects.filter(pk=self.plain.pk).update(active=False)
        self.assertEqual(self.api("store_miniapp_check", body).json()["code"], "product_unavailable")
        self.assertEqual(Order.objects.count(), 0)

    def test_order_payload_and_overdue_orders(self):
        for _ in range(3):
            self.order(expires_at=timezone.now() - timedelta(minutes=1))
        r = self.api("store_miniapp_order", {"product": self.double.pk, "quantity": 1, "game_id": "123", "zone_id": "45"})
        self.assertEqual(r.status_code, 201)  # overdue orders do not hold the open-order cap
        o = r.json()["order"]
        self.assertEqual(o["bonus_note"], buyer.BONUS_NOTE)
        self.assertIn("Участие в турнире", " ".join(o["pay_steps"]))
        self.assertIn("по сумме и времени", " ".join(o["pay_steps"]))
        old = Order.objects.filter(status=S.EXPIRED).first()
        d = self.api("store_miniapp_order_detail", args=[old.id]).json()["order"]
        self.assertIn("Время на оплату истекло", d["next"])
        self.api("store_miniapp_pay", {"reference": ""}, args=[o["id"]])  # the receipt number is optional
        d = self.api("store_miniapp_order_detail", args=[o["id"]]).json()["order"]
        self.assertIn("Оператор проверяет оплату", d["next"])


class NextStepTests(Base):
    def test_every_status_has_a_text(self):
        o = self.order()
        for status in S.values:
            o.status = status
            self.assertTrue(buyer.next_step(o, self.cfg), status)
        self.assertEqual(services.ALLOWED[(S.AWAITING_PAYMENT, S.EXPIRED)], {"system", "staff"})


class StoreTeamOnlyTests(TestCase):
    def test_organizer_outside_store_team_sees_nothing_superuser_sees_all(self):
        # audit A1.3: a superuser runs the shop without the group; a plain organizer (is_staff) still sees nothing
        from django.contrib.auth.models import Group
        from store.access import ADMIN_TABS
        User = get_user_model()
        outsider = User.objects.create(username="org", is_staff=True)
        superuser = User.objects.create(username="root", is_staff=True, is_superuser=True)
        member = User.objects.create(username="owner", is_staff=True, is_superuser=True)
        member.groups.add(Group.objects.get_or_create(name="store_operator")[0])
        names = ["store_home", "store_orders"] + [name for name, _ in ADMIN_TABS]
        self.client.force_login(outsider)
        for name in names:
            self.assertEqual(self.client.get(reverse(name)).status_code, 403, name)
        self.assertNotContains(self.client.get(reverse("console_overview")), "Управление магазином")
        self.client.force_login(superuser)
        for name in names:
            self.assertEqual(self.client.get(reverse(name)).status_code, 200, name)
        self.client.force_login(member)
        for name in names:
            self.assertEqual(self.client.get(reverse(name)).status_code, 200, name)
        self.assertContains(self.client.get(reverse("console_overview")), "Управление магазином")
