# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
import io
import json
import urllib.error
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from store import fulfilment, services, smileone
from store.models import Order, Product, StoreSettings, SupplierLedger

S = Order.Status
CFG = dict(SMILEONE_ENABLED=True, SMILEONE_UID="u1", SMILEONE_EMAIL="a@b.c", SMILEONE_KEY="secret-key", SMILEONE_BASE_URL="https://smile.test", SMILEONE_AUTO=True, SMILEONE_MODE="api")


class FakeResp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def reply(obj):
    return FakeResp(json.dumps(obj).encode())


@override_settings(**CFG)
class ClientTests(TestCase):
    def test_sign_is_double_md5_of_sorted_params(self):
        import hashlib
        base = "email=a@b.c&time=1&uid=u1&key"
        inner = hashlib.md5(base.encode()).hexdigest()
        expected = hashlib.md5(inner.encode()).hexdigest()
        self.assertEqual(smileone.sign({"uid": "u1", "time": "1", "email": "a@b.c"}, "key"), expected)
        self.assertEqual(smileone.sign({"time": "1", "email": "a@b.c", "uid": "u1"}, "key"),
                         smileone.sign({"uid": "u1", "email": "a@b.c", "time": "1"}, "key"))

    def test_ok_and_error_parsing(self):
        with mock.patch("urllib.request.urlopen", return_value=reply({"status": 200, "order_id": "SO1"})) as m:
            self.assertEqual(smileone.create_order("1", "2", "p"), "SO1")
            req = m.call_args[0][0]
            self.assertEqual(req.full_url, "https://smile.test/smilecoin/api/createorder")
            self.assertNotIn(b"secret-key", req.data)
        with mock.patch("urllib.request.urlopen", return_value=reply({"status": 201, "message": "no money"})):
            with self.assertRaises(smileone.SmileOneError) as ctx:
                smileone.create_order("1", "2", "p")
            self.assertFalse(ctx.exception.outcome_unknown)
            self.assertNotIn("secret-key", ctx.exception.message)
        with mock.patch("urllib.request.urlopen", side_effect=urllib.error.URLError("timeout")):
            with self.assertRaises(smileone.SmileOneError) as ctx:
                smileone.create_order("1", "2", "p")
            self.assertTrue(ctx.exception.outcome_unknown)
        with mock.patch("urllib.request.urlopen", return_value=reply({"status": 200, "balance": "55"})):
            self.assertEqual(smileone.query_points(), "55")
        with mock.patch("urllib.request.urlopen", return_value=reply({"status": 200, "username": "Nick"})):
            self.assertEqual(smileone.get_role("1", "2"), "Nick")

    @override_settings(SMILEONE_KEY="")
    def test_not_configured(self):
        self.assertFalse(smileone.is_configured())


class Base(TestCase):
    def setUp(self):
        User = get_user_model()
        self.root = User.objects.create(username="root", is_staff=True, is_superuser=True); __import__("store.access", fromlist=["x"]).operator_group().user_set.add(self.root)
        self.player = User.objects.create(username="player")
        self.product = Product.objects.create(code="d86", base=78, bonus=8, price_kzt=589, cost_coins=400, max_qty=5,
                                              supplier_product_id="P86")

    def paid_order(self, qty=1, **kw):
        order = Order.objects.create(number=Order.objects.count() + 1, user=self.player, product=self.product, quantity=qty,
                                     unit_price_kzt=589, amount_kzt=589 * qty, game_id="123", zone_id="45",
                                     status=S.PAYMENT_REVIEW, payment_reference="R%d" % Order.objects.count(),
                                     payment_submitted_at=timezone.now(), **kw)
        return order

    def confirm(self, order):
        stamp = order.payment_submitted_at.isoformat()
        with self.captureOnCommitCallbacks(execute=True):
            services.confirm_payment(order, self.root, stamp)
        order.refresh_from_db()
        return order


@override_settings(**CFG)
class AutoFulfilTests(Base):
    def test_success_delivers_with_refs_and_ledger(self):
        order = self.paid_order(qty=2)
        with mock.patch("store.smileone.create_order", side_effect=["A1", "A2"]) as m:
            order = self.confirm(order)
        self.assertEqual(m.call_count, 2)
        self.assertEqual(order.status, S.DELIVERED)
        self.assertEqual(order.supplier_reference, "A1, A2")
        self.assertEqual(order.supplier_cost_coins, 800)
        self.assertEqual(SupplierLedger.objects.get(order=order).amount_coins, -800)
        self.assertFalse(order.manual)

    def test_failure_marks_failed_no_double_call(self):
        order = self.paid_order(qty=2)
        err = smileone.SmileOneError("нет средств")
        with mock.patch("store.smileone.create_order", side_effect=["A1", err]) as m:
            order = self.confirm(order)
        self.assertEqual(m.call_count, 2)
        self.assertEqual(order.status, S.FAILED)
        self.assertEqual(services.unit_refs(order), ["A1"])
        with mock.patch("store.smileone.create_order") as m2:
            self.assertIsNone(fulfilment.auto_fulfil(order.pk))
        m2.assert_not_called()

    def test_unknown_timeout_fails_without_retry(self):
        order = self.paid_order()
        err = smileone.SmileOneError("таймаут", retryable=True, outcome_unknown=True, kind="network")
        with mock.patch("store.smileone.create_order", side_effect=err) as m:
            order = self.confirm(order)
        self.assertEqual(m.call_count, 1)
        self.assertEqual(order.status, S.FAILED)
        note = order.events.filter(to_status=S.FAILED).last().note
        self.assertIn("проверьте в кабинете Smile One", note)

    def test_disabled_or_unmapped_stays_paid(self):
        order = self.paid_order()
        with override_settings(SMILEONE_ENABLED=False), mock.patch("store.smileone.create_order") as m:
            order = self.confirm(order)
        m.assert_not_called()
        self.assertEqual(order.status, S.PAID)
        self.product.supplier_product_id = ""
        self.product.save()
        other = self.paid_order()
        with mock.patch("store.smileone.create_order") as m:
            other = self.confirm(other)
        m.assert_not_called()
        self.assertEqual(other.status, S.PAID)

    def test_too_many_units_stays_for_manual_desk(self):
        self.product.max_qty = 9
        self.product.save()
        order = self.paid_order(qty=6)
        with mock.patch("store.smileone.create_order") as m:
            order = self.confirm(order)
        m.assert_not_called()
        self.assertEqual(order.status, S.PAID)


class NotConfiguredTests(Base):
    def test_default_not_configured_stays_paid(self):
        order = self.paid_order()
        with mock.patch("store.smileone.create_order") as m:
            order = self.confirm(order)
        m.assert_not_called()
        self.assertEqual(order.status, S.PAID)


@override_settings(**CFG)
class CheckoutNicknameTests(Base):
    def post(self, **kw):
        url = reverse("store_checkout")
        self.client.force_login(self.root)
        self.client.get(url, {"product": "d86"})
        token = self.client.session["store_form_tokens"][-1]
        data = {"product": "d86", "step": "create", "token": token, "game_id": "123", "zone_id": "45", "quantity": "1", "confirmed": "1"}
        data.update(kw)
        return self.client.post(url, data)

    def test_nickname_saved(self):
        with mock.patch("store.smileone.get_role", return_value="ProGamer"):
            self.post()
        self.assertEqual(Order.objects.get().nickname, "ProGamer")

    def test_account_not_found_blocks(self):
        with mock.patch("store.smileone.get_role", side_effect=smileone.SmileOneError("nope")):
            r = self.post()
        self.assertEqual(r.status_code, 400)
        self.assertContains(r, "Аккаунт не найден", status_code=400)
        self.assertEqual(Order.objects.count(), 0)

    def test_supplier_unreachable_fails_open(self):
        err = smileone.SmileOneError("net", retryable=True, kind="network")
        with mock.patch("store.smileone.get_role", side_effect=err):
            self.post()
        self.assertEqual(Order.objects.count(), 1)


@override_settings(**CFG)
class SettingsButtonTests(Base):
    def test_superuser_only(self):
        url = reverse("store_admin_settings_smileone")
        operator = get_user_model().objects.create(username="op", is_staff=True)
        operator.groups.add(__import__("django.contrib.auth.models", fromlist=["Group"]).Group.objects.get_or_create(name="store_operator")[0])
        self.client.force_login(operator)
        with mock.patch("store.smileone.query_points", return_value="9") as m:
            self.assertEqual(self.client.post(url).status_code, 403)
        m.assert_not_called()
        self.client.force_login(self.root)
        with mock.patch("store.smileone.query_points", return_value="9"):
            r = self.client.post(url, follow=True)
        self.assertContains(r, "баланс 9")
        self.assertNotContains(r, "secret-key")
        self.assertContains(r, "Smile One API: включено")
