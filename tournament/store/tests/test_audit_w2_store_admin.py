# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
"""Audit wave 2, W2-2: store admin - unpaid by operator, order card groups, soft balance captions, wallet debit."""
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from store import loyalty, services
from store.access import operator_group
from store.models import Order, Product, StoreSettings, SupplierLedger, WalletEntry

User = get_user_model()
S = Order.Status


class Base(TestCase):
    def setUp(self):
        self.op = User.objects.create_user('op')
        self.op.groups.add(operator_group())
        self.organizer = User.objects.create_user('org', is_staff=True)
        self.root = User.objects.create_user('root', is_staff=True, is_superuser=True)
        self.buyer = User.objects.create_user('buyer')
        StoreSettings.objects.update_or_create(pk=StoreSettings.load().pk, defaults={'public_enabled': True})
        self.product = Product.objects.create(code='d86', base=86, price_kzt=589)
        self.order = services.create_order(user=self.buyer, product=self.product, game_id='5', zone_id='6')
        self.action = reverse('store_admin_order_action', args=[self.order.pk])
        self.detail = reverse('store_admin_order', args=[self.order.pk])


class UnpaidByOperatorTests(Base):
    def test_operator_unpaid_with_reason_logged(self):
        self.client.force_login(self.op)
        self.client.post(self.action, {'to': 'paid', 'unpaid_reason': 'приз победителю'})
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, S.PAID)
        ev = self.order.events.filter(to_status=S.PAID).last()
        self.assertEqual(ev.actor, self.op)
        self.assertIn('Без оплаты: приз победителю', ev.note)

    def test_operator_unpaid_without_reason_refused(self):
        self.client.force_login(self.op)
        self.client.post(self.action, {'to': 'paid'})
        self.client.post(self.action, {'to': 'paid', 'note': 'Без оплаты:   '})
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, S.AWAITING_PAYMENT)

    def test_organizer_is_forbidden(self):
        self.client.force_login(self.organizer)
        self.assertEqual(self.client.post(self.action, {'to': 'paid', 'unpaid_reason': 'x'}).status_code, 403)
        self.assertEqual(self.client.get(self.detail).status_code, 403)

    def test_caption_shown_to_operator(self):
        self.client.force_login(self.op)
        self.assertContains(self.client.get(self.detail), 'Без номера Kaspi')

    def test_manual_order_no_payment_open_to_operator_issued_still_superuser(self):
        self.client.force_login(self.op)
        data = {'product': self.product.pk, 'quantity': 1, 'game_id': '1', 'zone_id': '2', 'reason': 'приз'}
        self.client.post(reverse('store_admin_manual'), {**data, 'no_payment': '1'})
        self.assertEqual(Order.objects.get(channel=Order.Channel.ADMIN).status, S.PAID)
        self.client.post(reverse('store_admin_manual'), {**data, 'already_issued': '1'})
        self.assertEqual(Order.objects.filter(channel=Order.Channel.ADMIN).count(), 1)


class OrderCardGroupsTests(Base):
    def test_headings_and_groups(self):
        self.client.force_login(self.op)
        html = self.client.get(self.detail).content.decode()
        self.assertIn('Основные действия', html)
        self.assertIn('Дополнительно', html)
        self.assertIn('Подтвердить оплату', html)
        self.assertIn('Отменить заказ', html)
        self.assertLess(html.index('Подтвердить оплату'), html.index('Дополнительно'))
        self.assertGreater(html.index('Отменить заказ'), html.index('Дополнительно'))


class BalanceCaptionTests(Base):
    def test_captions_and_no_contradictory_warning(self):
        SupplierLedger.objects.create(kind=SupplierLedger.Kind.ADJUST, amount_coins=-10000, note='t', actor=self.root)
        self.client.force_login(self.op)
        for name in ('store_admin_purchasing', 'store_admin_ledger'):
            html = self.client.get(reverse(name)).content.decode()
            self.assertIn('Ручной учёт', html)
            self.assertNotIn('Очередь ≈', html)
            self.assertIn('внесите пополнение', html.lower())

    def test_missing_cost_message(self):
        services.transition(self.order, S.PAID, actor=self.root, role='staff', note='Без оплаты: тест')
        self.client.force_login(self.op)
        html = self.client.get(reverse('store_admin_purchasing')).content.decode()
        self.assertNotIn('Очередь ≈', html)
        self.assertIn('не задана себестоимость', html)


class WalletAdjustTests(Base):
    def post(self, **kw):
        self.client.force_login(self.root)
        return self.client.post(reverse('store_admin_customer_wallet', args=[self.buyer.pk]), kw)

    def test_default_kind_is_adjust(self):
        self.client.force_login(self.root)
        html = self.client.get(reverse('store_admin_customer', args=[self.buyer.pk])).content.decode()
        self.assertLess(html.index('Корректировка'), html.index('Приз'))
        self.assertIn('Списать', html)

    def test_credit_and_debit(self):
        self.post(amount='500', direction='credit', note='бонус')
        self.assertEqual(loyalty.balance(self.buyer), 500)
        self.post(amount='200', direction='debit', note='ошибка начисления')
        self.assertEqual(loyalty.balance(self.buyer), 300)
        self.assertEqual(WalletEntry.objects.filter(user=self.buyer).order_by('pk').last().amount_kzt, -200)

    def test_debit_cannot_go_negative(self):
        self.post(amount='50', direction='debit', note='x')
        self.assertEqual(loyalty.balance(self.buyer), 0)

    def test_operator_still_forbidden(self):
        self.client.force_login(self.op)
        r = self.client.post(reverse('store_admin_customer_wallet', args=[self.buyer.pk]), {'amount': '5', 'note': 'x'})
        self.assertEqual(r.status_code, 403)
