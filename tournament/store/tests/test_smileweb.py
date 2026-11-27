# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
"""Robot (web-flow) Smile One client: HTTP is mocked, nothing leaves the test."""
import json
from decimal import Decimal
from unittest import mock

from django.test import TestCase, override_settings

from store import smileone, smileweb

SHOP = '<form id="ppay" action="/merchant/mobilelegends/pay" method="post"><input type="hidden" name="_csrf" value="TOKEN"></form>'


def balance_page(value):
    return f'<div class="reddem-account">Saldo</div><p class="palancep"><i class="remaining"> {value} </i></p>'


@override_settings(SMILEONE_MODE="web", SMILEONE_WEB_COOKIE="PHPSESSID=abc; _csrf=def", SMILEONE_ENABLED=True)
class SmileWebTests(TestCase):
    def run_flow(self, balances, pay_reply="ok", query=None, role=None):
        calls = []
        balances = list(balances)

        def fake(session, path, data=None, ajax=False, write=False):
            calls.append((path, data))
            if path == smileweb.SHOP_PATH:
                return SHOP, "https://www.smile.one" + path
            if path == smileweb.BALANCE_PATH:
                return balance_page(balances.pop(0) if len(balances) > 1 else balances[0]), "u"
            if path.endswith("/checkrole"):
                return json.dumps(role or {"code": 200, "username": "Yotta"}), "u"
            if path.endswith("/query"):
                return json.dumps(query or {"code": 200, "flowid": "F1"}), "u"
            if path.endswith("/pay"):
                if isinstance(pay_reply, Exception):
                    raise pay_reply
                return pay_reply, "u"
            raise AssertionError(path)

        with mock.patch.object(smileweb._Session, "_request", fake), mock.patch.object(smileweb.time, "sleep"):
            try:
                return smileone.create_order("1416565279", "15858", "22590", expected_coins=Decimal("40")), calls, None
            except smileone.SmileOneError as exc:
                return None, calls, exc

    def test_success_is_decided_by_balance_drop(self):
        ref, calls, err = self.run_flow(["3200.0", "3161.0"])
        self.assertIsNone(err)
        self.assertIn("F1", ref)
        self.assertIn("39.0SC", ref)
        pay = [d for p, d in calls if p.endswith("/pay")]
        self.assertEqual(len(pay), 1)
        self.assertEqual((pay[0]["pay_methond"], pay[0]["product_id"], pay[0]["flowid"], pay[0]["_csrf"]), ("smilecoin", "22590", "F1", "TOKEN"))

    def test_no_charge_is_a_clean_refusal(self):
        ref, calls, err = self.run_flow(["3200.0", "3200.0"])
        self.assertFalse(err.outcome_unknown)
        self.assertEqual(len([1 for p, _ in calls if p.endswith("/pay")]), 1)

    def test_wrong_amount_is_outcome_unknown(self):
        _, _, err = self.run_flow(["3200.0", "3000.0"])
        self.assertTrue(err.outcome_unknown)

    def test_low_balance_and_bad_account_stop_before_payment(self):
        _, calls, err = self.run_flow(["10.0"])
        self.assertIn("На балансе", err.message)
        self.assertFalse([1 for p, _ in calls if p.endswith("/pay")])
        _, calls, err = self.run_flow(["3200.0"], role={"code": 201, "info": "ID inválido"})
        self.assertEqual(err.kind, "api")
        self.assertFalse([1 for p, _ in calls if p.endswith("/pay")])

    def test_pay_error_with_charge_counts_as_bought(self):
        ref, _, err = self.run_flow(["3200.0", "3160.0"], pay_reply=smileone.SmileOneError("HTTP 500", outcome_unknown=True))
        self.assertIsNone(err)
        self.assertIn("40.0SC", ref)

    def test_nickname_and_balance(self):
        def fake(session, path, data=None, ajax=False, write=False):
            if path == smileweb.SHOP_PATH:
                return SHOP, "u"
            if path == smileweb.BALANCE_PATH:
                return balance_page("3200.0"), "u"
            return json.dumps({"code": 200, "username": "Yotta"}), "u"
        with mock.patch.object(smileweb._Session, "_request", fake):
            self.assertEqual(smileone.get_role("1", "2"), "Yotta")
            self.assertEqual(smileone.query_points(), "3200.0")
        self.assertTrue(smileone.is_configured())

    @override_settings(SMILEONE_WEB_COOKIE="")
    def test_not_configured_without_cookie(self):
        self.assertFalse(smileone.is_configured())
