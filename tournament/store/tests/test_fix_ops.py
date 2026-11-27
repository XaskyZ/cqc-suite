# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from store import admin_analytics, admin_payments, notify, services
from store.models import Order, OrderEvent, Product, SupplierLedger

S = Order.Status


class OpsTests(TestCase):
    def setUp(self):
        U = get_user_model()
        self.staff = U.objects.create(username="adm", is_staff=True)
        self.staff2 = U.objects.create(username="adm2", is_staff=True)
        self.root = U.objects.create(username="root", is_staff=True, is_superuser=True)
        self.user = U.objects.create(username="u")
        self.product = Product.objects.create(code="d86", base=78, bonus=8, price_kzt=589, cost_coins=500, max_qty=50)
        self.nocost = Product.objects.create(code="d10", base=10, bonus=0, price_kzt=100, max_qty=50)
        from store.access import operator_group
        self.staff.groups.add(operator_group())
        self.staff2.groups.add(operator_group())
        self.client.force_login(self.staff)

    def order(self, product=None, qty=1, user=None):
        o = services.create_order(user=self.staff, product=product or self.product, quantity=qty, game_id="123", zone_id="45")
        Order.objects.filter(pk=o.pk).update(user=user or self.user)
        return Order.objects.get(pk=o.pk)

    def paid(self, **kw):
        o = self.order(**kw)
        services.transition(o, S.PAID, actor=self.staff, note="Без оплаты: тест")
        return o

    def working(self, **kw):
        o = self.paid(**kw)
        services.transition(o, S.PURCHASING, actor=self.staff)
        return Order.objects.get(pk=o.pk)

    def step(self, o, **data):
        return self.client.post(reverse("store_admin_purchase_step", args=[o.id]), data)

    # 1 failed block
    def test_failed_block_retry_refund(self):
        o = self.working()
        services.transition(o, S.FAILED, actor=self.staff, note="нет")
        self.assertContains(self.client.get(reverse("store_admin_purchasing")), "ОШИБКИ ВЫДАЧИ")
        self.step(o, action="retry")
        o.refresh_from_db()
        self.assertEqual(o.status, S.PURCHASING)
        services.transition(o, S.FAILED, actor=self.staff, note="нет")
        self.step(o, action="refund", note="")
        o.refresh_from_db()
        self.assertEqual(o.status, S.FAILED)
        self.step(o, action="refund", note="возврат")
        o.refresh_from_db()
        self.assertEqual(o.status, S.REFUNDED)

    def test_failed_notifies_staff(self):
        o = self.working()
        client = mock.Mock()
        with mock.patch.object(notify, "_enabled", return_value=True), \
                mock.patch.object(notify, "_staff_ids", return_value=[1]), \
                mock.patch("store.bot.order_line", return_value="x"), mock.patch("store.bot.order_buttons", return_value=None):
            notify.order_changed(o.pk, S.PURCHASING, S.FAILED, client=client)
        self.assertTrue(client.call.called)

    # 2 ledger
    def test_delivery_cost_default_and_required(self):
        o = self.working(qty=2)
        services.transition(o, S.DELIVERED, actor=self.staff, note="ок", supplier_reference="R")
        self.assertEqual(SupplierLedger.objects.get(order=o).amount_coins, -1000)
        o2 = self.working(product=self.nocost)
        with self.assertRaises(ValidationError):
            services.transition(o2, S.DELIVERED, actor=self.staff, supplier_reference="R")
        services.transition(o2, S.DELIVERED, actor=self.staff, supplier_reference="R", supplier_cost_coins=70)
        self.assertEqual(SupplierLedger.objects.get(order=o2).amount_coins, -70)

    def test_refund_after_delivery_counts_loss(self):
        o = self.working()
        services.transition(o, S.DELIVERED, actor=self.staff, supplier_reference="R")
        services.transition(o, S.REFUNDED, actor=self.staff, note="возврат")
        ev = OrderEvent.objects.get(order=o, action="refund")
        self.assertEqual(ev.data["supplier_cost_coins"], "500")  # coins are journaled as text
        data = admin_analytics.compute("all")
        self.assertEqual(data["refund_loss"], 500)
        self.assertEqual(data["refunded_amount"], 589)
        self.assertEqual(data["revenue"], 0)

    # 3 batch only PAID
    def test_batch_only_paid(self):
        self.paid()
        self.working()
        resp = self.client.get(reverse("store_admin_purchasing"))
        self.assertEqual(resp.context["groups"][0]["orders"], 1)
        self.assertEqual(len(resp.context["working"]), 1)

    # 4 units
    def test_unit_progress(self):
        o = self.working(qty=2)
        with self.assertRaises(ValidationError):
            services.transition(o, S.DELIVERED, actor=self.staff, supplier_reference="A")
        self.step(o, action="unit", ref="A1")
        self.step(o, action="unit", ref="A2")
        self.assertContains(self.client.get(reverse("store_admin_purchasing")), "Куплено 2 из 2")
        self.step(o, action="deliver", supplier_reference="")
        o.refresh_from_db()
        self.assertEqual(o.status, S.DELIVERED)
        self.assertEqual(o.supplier_reference, "A1, A2")

    # 5 payment safety
    def test_self_confirm_forbidden(self):
        o = self.order(user=self.staff)
        with self.assertRaises(ValidationError):
            services.transition(o, S.PAID, actor=self.staff, note="Без оплаты: х")
        services.transition(o, S.PAID, actor=self.root, note="Без оплаты: х")
        with self.assertRaises(ValidationError):
            services.transition(self.order(), S.PAID, actor=self.staff)

    def test_confirm_payment_stale(self):
        o = self.order()
        services.transition(o, S.PAYMENT_REVIEW, role="customer", actor=self.user, payment_reference="K1")
        o.refresh_from_db()
        with self.assertRaises(ValidationError):
            services.confirm_payment(o, self.staff, "bad")
        services.confirm_payment(o, self.staff, o.payment_submitted_at.isoformat())
        o.refresh_from_db()
        self.assertEqual(o.status, S.PAID)

    # 6 claim conflicts
    def test_claim_conflict_and_owner(self):
        o = self.working()
        with self.assertRaisesMessage(ValidationError, "Уже взял(а) adm"):
            services.transition(o, S.PURCHASING, actor=self.staff2)
        with self.assertRaisesMessage(ValidationError, "Уже взял(а) adm"):
            services.transition(o, S.PAID, actor=self.staff2)
        services.transition(o, S.PAID, actor=self.root)

    # 7 expired
    def test_expired_late_payment(self):
        o = self.order()
        services.transition(o, S.EXPIRED, role="system")
        services.transition(o, S.PAYMENT_REVIEW, actor=self.staff, payment_reference="LATE1")
        o2 = self.order()
        services.transition(o2, S.EXPIRED, role="system")
        services.transition(o2, S.PAID, actor=self.staff, note="Без оплаты: поздно")

    # 8 kpi + 11 csv
    def test_kpis_exclude_admin_and_refunded(self):
        a = self.paid()
        b = self.paid()
        services.transition(b, S.REFUNDED, actor=self.staff, note="x")
        c = services.create_order(user=self.staff, product=self.product, quantity=1, game_id="1", zone_id="2", channel=Order.Channel.ADMIN)
        services.transition(c, S.PAID, actor=self.root, note="Без оплаты: приз")
        self.assertEqual(admin_payments.kpis()["d30"], a.amount_kzt)

    def test_csv_neutralized(self):
        self.assertEqual(admin_payments.safe_cell("=1+1"), "'=1+1")
        self.assertEqual(admin_payments.safe_cell(5), "5")
        o = self.order()
        services.transition(o, S.PAYMENT_REVIEW, role="customer", actor=self.user, payment_reference="K9")
        o.refresh_from_db()
        services.confirm_payment(o, self.staff, o.payment_submitted_at.isoformat())
        OrderEvent.objects.filter(order=o, to_status=S.PAID).count()
        resp = self.client.get(reverse("store_admin_payments"), {"export": "csv"})
        self.assertEqual(resp.status_code, 200)

    # 9 notifications
    def test_customer_texts_and_balance_alert(self):
        o = self.order()
        client = mock.Mock()
        from arena.models import TelegramIdentity
        TelegramIdentity.objects.create(user=self.user, telegram_id=77) if hasattr(TelegramIdentity, "telegram_id") else None
        self.assertIn(S.FAILED, notify.CUSTOMER_TEXT)
        self.assertIn(S.EXPIRED, notify.CUSTOMER_TEXT)
        self.working(qty=3)
        with mock.patch.object(notify, "_enabled", return_value=True), mock.patch.object(notify, "_staff_ids", return_value=[1]):
            self.assertTrue(notify.low_balance_check(client=client))
        self.assertTrue(client.call.called)

    def test_stale_alert(self):
        o = self.paid()
        Order.objects.filter(pk=o.pk).update(payment_confirmed_at=timezone.now() - timezone.timedelta(minutes=45))
        client = mock.Mock()
        from django.core.cache import cache
        cache.delete("store-stale-alert")
        with mock.patch.object(notify, "_enabled", return_value=True), mock.patch.object(notify, "_staff_ids", return_value=[1]):
            self.assertEqual(notify.stale_orders_alert(client=client), 1)

    # 10 search + summary
    def test_search_and_summary(self):
        self.paid()
        resp = self.client.get(reverse("store_admin_purchasing"), {"q": "123"})
        self.assertEqual(len(resp.context["paid"]), 1)
        resp = self.client.get(reverse("store_admin_purchasing"), {"q": "999999"})
        self.assertEqual(len(resp.context["paid"]), 0)
        resp = self.client.get(reverse("store_admin_purchasing"))
        self.assertEqual(resp.context["summary"][0]["name"], "adm")
