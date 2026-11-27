# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
import hashlib
import hmac
import json
import time
from urllib.parse import urlencode

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from arena.models import TelegramIdentity
from store.models import Order, Product, StoreSettings

TOKEN = "123:TESTTOKEN"


def init_data(tg_id, token=TOKEN, auth_date=None, tamper=False, start=None):
    fields = {"auth_date": str(auth_date or int(time.time())), "query_id": "AAA",
              "user": json.dumps({"id": tg_id, "first_name": "T"})}
    if start:
        fields["start_param"] = start
    check = "\n".join(f"{k}={v}" for k, v in sorted(fields.items()))
    secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    fields["hash"] = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    if tamper:
        fields["query_id"] = "BBB"
    return urlencode(fields)


@override_settings(TELEGRAM_BOT_TOKEN=TOKEN)
class MiniAppTests(TestCase):
    def setUp(self):
        U = get_user_model()
        self.staff = U.objects.create(username="adm", is_staff=True)
        self.staff.groups.add(__import__("django.contrib.auth.models", fromlist=["Group"]).Group.objects.get_or_create(name="store_operator")[0])
        self.user = U.objects.create(username="buyer")
        TelegramIdentity.objects.create(user=self.staff, telegram_id=111)
        TelegramIdentity.objects.create(user=self.user, telegram_id=222)
        self.product = Product.objects.create(code="d86", base=78, bonus=8, price_kzt=589)
        StoreSettings.objects.update_or_create(pk=1, defaults={"kaspi_url": "https://pay.kaspi.kz/x"})

    def get(self, name, tg=111, **kw):
        return self.client.get(reverse(name), HTTP_X_TELEGRAM_INIT_DATA=init_data(tg, **kw))

    def post(self, url, data, tg=111):
        return self.client.post(url, json.dumps(data), content_type="application/json",
                                HTTP_X_TELEGRAM_INIT_DATA=init_data(tg))

    def test_valid_accepted(self):
        r = self.get("store_miniapp_catalog")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["products"][0]["price"], 589)

    def test_tampered_old_missing_rejected(self):
        self.assertEqual(self.get("store_miniapp_catalog", tamper=True).status_code, 401)
        self.assertEqual(self.get("store_miniapp_catalog", auth_date=int(time.time()) - 90000).status_code, 401)
        self.assertEqual(self.get("store_miniapp_catalog", token="9:OTHER").status_code, 401)
        self.assertEqual(self.client.get(reverse("store_miniapp_catalog")).status_code, 401)

    def test_non_staff_403_while_closed(self):
        self.assertEqual(self.get("store_miniapp_catalog", tg=222).status_code, 403)
        self.assertEqual(self.get("store_miniapp_catalog", tg=999).status_code, 403)
        StoreSettings.objects.filter(pk=1).update(public_enabled=True)
        self.assertEqual(self.get("store_miniapp_catalog", tg=222).status_code, 200)

    def test_create_and_pay(self):
        r = self.post(reverse("store_miniapp_order"), {"product": self.product.pk, "quantity": 2,
                                                       "game_id": "123456", "zone_id": "1234"})
        self.assertEqual(r.status_code, 201)
        o = Order.objects.get()
        self.assertEqual((o.channel, o.amount_kzt, o.user), ("miniapp", 1178, self.staff))
        r = self.post(reverse("store_miniapp_pay", args=[o.id]), {"reference": "OP-1"})
        self.assertEqual(r.status_code, 200)
        o.refresh_from_db()
        self.assertEqual((o.status, o.payment_reference), ("review", "OP-1"))
        self.assertEqual(self.get("store_miniapp_orders").json()["orders"][0]["code"], o.code)
        self.assertEqual(self.get("store_miniapp_order").status_code, 405)

    def test_csp_headers(self):
        r = self.client.get(reverse("store_miniapp"))
        self.assertEqual(r.status_code, 200)
        csp = r["Content-Security-Policy"]
        self.assertIn("frame-ancestors https://web.telegram.org https://*.telegram.org", csp)
        self.assertIn("script-src 'self'", csp)
        self.assertNotIn("X-Frame-Options", r)
        other = self.client.get("/login/")
        self.assertIn("frame-ancestors 'none'", other["Content-Security-Policy"])

    # ---- cart, wallet, reorder, auto-accounts

    def test_unlinked_user_gets_account_when_open(self):
        StoreSettings.objects.filter(pk=1).update(public_enabled=True)
        r = self.get("store_miniapp_session", tg=777)
        self.assertEqual(r.status_code, 200)
        self.assertTrue(TelegramIdentity.objects.filter(telegram_id=777).exists())
        j = r.json()
        self.assertEqual(j["wallet"], 0)
        self.assertIsNone(j["coupon"])
        self.assertIn("?start=ref_", j["referral"]["link"])

    def test_cart_order_two_products_saves_account(self):
        p2 = Product.objects.create(code="d172", base=156, bonus=16, price_kzt=1100)
        r = self.post(reverse("store_miniapp_order"), {"items": [{"id": self.product.pk, "qty": 2}, {"id": p2.pk, "qty": 1}],
                                                       "game_id": "123456", "zone_id": "1234"})
        self.assertEqual(r.status_code, 201, r.content)
        o = Order.objects.get()
        self.assertEqual(len(o.lines()), 2)
        self.assertEqual(o.amount_kzt, 589 * 2 + 1100)
        self.assertEqual(r.json()["order"]["status"], "awaiting")
        acc = self.get("store_miniapp_session").json()["accounts"]
        self.assertEqual((acc[0]["game_id"], acc[0]["zone_id"]), ("123456", "1234"))

    def test_use_wallet_pays_fully(self):
        from store import loyalty
        from store.models import WalletEntry
        loyalty.credit(self.staff, 5000, WalletEntry.Kind.PRIZE)
        r = self.post(reverse("store_miniapp_order"), {"items": [{"id": self.product.pk, "qty": 1}], "use_wallet": True,
                                                       "game_id": "123456", "zone_id": "1234"})
        self.assertEqual(r.status_code, 201, r.content)
        o = r.json()["order"]
        self.assertEqual((o["amount"], o["wallet"]), (0, 589))
        self.assertEqual(loyalty.balance(self.staff), 5000 - 589)

    def test_reorder_returns_lines(self):
        self.post(reverse("store_miniapp_order"), {"product": self.product.pk, "quantity": 2, "game_id": "123456", "zone_id": "1234"})
        o = Order.objects.get()
        r = self.post(reverse("store_miniapp_reorder"), {"order_id": str(o.id)})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["items"], [{"id": self.product.pk, "qty": 2, "active": True}])
        self.assertEqual(r.json()["account"]["game_id"], "123456")
        self.assertEqual(Order.objects.count(), 1)
        self.assertEqual(self.post(reverse("store_miniapp_reorder"), {"order_id": "nope"}).status_code, 404)

    def test_referral_via_start_param(self):
        from store import loyalty
        StoreSettings.objects.filter(pk=1).update(public_enabled=True)
        inviter = self.user
        r = self.client.get(reverse("store_miniapp_session"),
                            HTTP_X_TELEGRAM_INIT_DATA=init_data(888, start=loyalty.ref_code(inviter)))
        self.assertEqual(r.status_code, 200)
        new = TelegramIdentity.objects.get(telegram_id=888).user
        self.assertEqual(loyalty.profile(new).referred_by_id, inviter.pk)


@override_settings(TELEGRAM_BOT_TOKEN=TOKEN)
class MiniAppLeagueTests(TestCase):
    def setUp(self):
        from store.models import StoreAccount
        U = get_user_model()
        self.a = U.objects.create(username="a")
        self.b = U.objects.create(username="b")
        TelegramIdentity.objects.create(user=self.a, telegram_id=301)
        TelegramIdentity.objects.create(user=self.b, telegram_id=302)
        StoreSettings.objects.update_or_create(pk=1, defaults={"kaspi_url": "https://pay.kaspi.kz/x"})
        self.acc = StoreAccount.objects.create(user=self.a, game_id="1", zone_id="2")
        self.patch = __import__("unittest.mock", fromlist=["patch"]).patch("store.miniapp.can_access_store", return_value=True)
        self.patch.start()
        self.addCleanup(self.patch.stop)

    def call(self, name, tg, data=None):
        h = {"HTTP_X_TELEGRAM_INIT_DATA": init_data(tg)}
        if data is None:
            return self.client.get(reverse(name), **h)
        return self.client.post(reverse(name), json.dumps(data), content_type="application/json", **h)

    def test_league_shape(self):
        j = self.call("store_miniapp_league", 301).json()
        self.assertTrue(j["ok"])
        for k in ("season", "place", "spent", "rank", "top", "ladder", "prizes_enabled"):
            self.assertIn(k, j)
        self.assertIsNone(j["place"])
        self.assertTrue(j["ladder"])

    def test_account_delete_ownership(self):
        r = self.call("store_miniapp_account_delete", 302, {"id": self.acc.pk})
        self.assertEqual(r.status_code, 404)
        from store.models import StoreAccount
        self.assertTrue(StoreAccount.objects.filter(pk=self.acc.pk).exists())
        self.assertEqual(self.call("store_miniapp_account_delete", 301, {"id": self.acc.pk}).status_code, 200)
        self.assertFalse(StoreAccount.objects.filter(pk=self.acc.pk).exists())
