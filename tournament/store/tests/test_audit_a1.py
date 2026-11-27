# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
"""Audit wave 1, block A1 (store side): the shop is run by the store_operator group or a superuser, never by the
tournament is_staff flag; an unpaid order is marked paid only by a superuser."""
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from store import services
from store.access import ADMIN_TABS, is_store_operator, operator_group
from store.models import Order, Product, StoreSettings

User = get_user_model()
S = Order.Status


class StoreAccessModelTests(TestCase):
    def setUp(self):
        self.op = User.objects.create_user('op')  # group only, no is_staff
        self.op.groups.add(operator_group())
        self.organizer = User.objects.create_user('org', is_staff=True)
        self.root = User.objects.create_user('root', is_staff=True, is_superuser=True)  # not in the group
        StoreSettings.load()

    def test_access_predicate(self):
        self.assertTrue(is_store_operator(self.op))
        self.assertTrue(is_store_operator(self.root))
        self.assertFalse(is_store_operator(self.organizer))
        self.op.is_active = False
        self.assertFalse(is_store_operator(self.op))

    def test_operator_without_is_staff_works_in_every_admin_tab(self):
        self.client.force_login(self.op)
        for name, _ in ADMIN_TABS:
            self.assertEqual(self.client.get(reverse(name)).status_code, 200, name)
        # no dead link to the tournament console (it would answer 403 for a store operator)
        self.assertNotContains(self.client.get(reverse('store_admin_orders')), 'Админка турнира')

    def test_organizer_gets_403_everywhere_in_store_admin(self):
        self.client.force_login(self.organizer)
        for name, _ in ADMIN_TABS:
            self.assertEqual(self.client.get(reverse(name)).status_code, 403, name)

    def test_superuser_without_group_has_full_access_including_superuser_actions(self):
        self.client.force_login(self.root)
        for name, _ in ADMIN_TABS:
            self.assertEqual(self.client.get(reverse(name)).status_code, 200, name)
        page = self.client.get(reverse('store_admin_settings')).content.decode()
        self.assertIn('суперпользователь · полный доступ', page)
        # operator management (superuser-only) works without the superuser being an operator
        candidate = User.objects.create_user('cand')
        self.client.post(reverse('store_admin_settings_operator', args=[candidate.pk]))
        self.assertTrue(candidate.groups.filter(name='store_operator').exists())
        self.assertFalse(User.objects.get(pk=candidate.pk).is_staff)

    def test_operator_cannot_use_superuser_only_actions(self):
        candidate = User.objects.create_user('cand2')
        self.client.force_login(self.op)
        self.assertEqual(self.client.post(reverse('store_admin_settings_operator', args=[candidate.pk])).status_code, 403)
        self.assertFalse(candidate.groups.exists())

    def test_transitions_are_allowed_for_operator_and_refused_for_organizer(self):
        buyer = User.objects.create_user('buyer')
        product = Product.objects.create(code='d1', base=1, price_kzt=100)
        StoreSettings.objects.filter(pk=StoreSettings.load().pk).update(public_enabled=True)
        order = services.create_order(user=buyer, product=product, game_id='5', zone_id='6')
        services.transition(order, S.PAYMENT_REVIEW, actor=buyer, role='customer', payment_reference='K-1')
        with self.assertRaises(Exception):
            services.transition(order, S.PAID, actor=self.organizer)
        self.assertEqual(services.transition(order, S.PAID, actor=self.op).status, S.PAID)


class UnpaidOrderOnlyBySuperuserTests(TestCase):
    """A1.2 (revised in W2-2): AWAITING -> PAID with «Без оплаты: …» is allowed for operators and superusers, a reason is required."""

    def setUp(self):
        self.op = User.objects.create_user('op')
        self.op.groups.add(operator_group())
        self.root = User.objects.create_user('root', is_staff=True, is_superuser=True)
        buyer = User.objects.create_user('buyer')
        StoreSettings.objects.update_or_create(pk=StoreSettings.load().pk, defaults={'public_enabled': True})
        self.product = Product.objects.create(code='d86', base=86, price_kzt=589)
        self.order = services.create_order(user=buyer, product=self.product, game_id='5', zone_id='6')
        self.url = reverse('store_admin_order_action', args=[self.order.pk])

    def test_operator_may_mark_unpaid_with_a_reason(self):
        self.client.force_login(self.op)
        self.client.post(self.url, {'to': 'paid', 'note': 'Без оплаты: подарок'}, follow=True)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, S.PAID)

    def test_operator_without_a_reason_is_refused_with_a_message(self):
        self.client.force_login(self.op)
        response = self.client.post(self.url, {'to': 'paid'}, follow=True)
        self.assertContains(response, 'Укажите номер операции Kaspi')
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, S.AWAITING_PAYMENT)

    def test_operator_with_payment_reference_still_confirms(self):
        self.client.force_login(self.op)
        self.client.post(self.url, {'to': 'paid', 'payment_reference': 'KASPI-777'})
        self.order.refresh_from_db()
        self.assertEqual((self.order.status, self.order.payment_reference), (S.PAID, 'KASPI-777'))

    def test_superuser_may_mark_unpaid(self):
        self.client.force_login(self.root)
        self.client.post(self.url, {'to': 'paid', 'note': 'Без оплаты: компенсация'})
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, S.PAID)

    def test_expired_order_without_reference_needs_a_reason(self):
        services.transition(self.order, S.EXPIRED, role='system')
        self.client.force_login(self.op)
        self.client.post(self.url, {'to': 'paid'})
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, S.EXPIRED)
        self.client.post(self.url, {'to': 'paid', 'note': 'Без оплаты: поздно'})
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, S.PAID)
