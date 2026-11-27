# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase

from arena.models import TelegramIdentity
from store import loyalty, services
from store.models import Coupon, Order, OrderItem, Product, StoreSettings, WalletEntry

S = Order.Status


def deliver(order, staff):
    services.transition(order, S.PAID, actor=staff, note="Без оплаты: тест") if order.status == S.AWAITING_PAYMENT else None
    return services.transition(order, S.DELIVERED, actor=staff, note="вручную")


class LoyaltyTests(TestCase):
    def setUp(self):
        User = get_user_model()
        StoreSettings.objects.update_or_create(pk=1, defaults={"public_enabled": True})
        self.staff = User.objects.create(username="op", is_staff=True, is_superuser=True)
        self.a = Product.objects.create(code="d86", base=78, bonus=8, price_kzt=1000, max_qty=5)
        self.b = Product.objects.create(code="d172", base=156, bonus=16, price_kzt=2000, max_qty=5)
        self.inviter = User.objects.create(username="inviter")
        self.friend, created = loyalty.ensure_user({"id": 5551, "first_name": "Друг", "username": "drug"})
        self.assertTrue(created)

    def order(self, user, **kw):
        kw.setdefault("items", [(self.a, 1)])
        return services.create_order(user=user, game_id="123456789", zone_id="1234", channel=Order.Channel.BOT, **kw)

    def test_ensure_user_is_idempotent_and_links_identity(self):
        again, created = loyalty.ensure_user({"id": 5551})
        self.assertFalse(created)
        self.assertEqual(again.pk, self.friend.pk)
        self.assertEqual(TelegramIdentity.objects.get(telegram_id=5551).username, "drug")
        self.assertFalse(self.friend.has_usable_password())
        self.assertFalse(self.friend.is_staff)

    def test_cart_order_lines_total_and_merge(self):
        order = self.order(self.inviter, items=[(self.a, 1), (self.b, 2), (self.a, 1)])
        self.assertEqual(order.amount_kzt, 2 * 1000 + 2 * 2000)
        self.assertEqual(order.quantity, 4)
        self.assertEqual(OrderItem.objects.filter(order=order).count(), 2)
        fresh = Order.objects.get(pk=order.pk)
        self.assertIn("×2", fresh.summary)
        with self.assertRaises(ValidationError):
            self.order(self.inviter, items=[(self.a, 6)])
        with self.assertRaises(ValidationError):
            self.order(self.inviter, items=[])

    def test_referral_welcome_discount_bonus_and_cashback(self):
        self.assertEqual(loyalty.attach_referral(self.friend, f"ref_{self.inviter.pk}", is_new=True), self.inviter)
        self.assertIsNone(loyalty.attach_referral(self.friend, f"ref_{self.inviter.pk}", is_new=True))  # only once
        order = self.order(self.friend, items=[(self.b, 1)])
        self.assertEqual((order.discount_kzt, order.amount_kzt), (60, 1940))  # 3% welcome
        deliver(order, self.staff)
        cash = WalletEntry.objects.get(user=self.inviter, kind=WalletEntry.Kind.CASHBACK)
        self.assertEqual(cash.amount_kzt, 19)  # 1% of what was paid
        self.assertTrue(Coupon.objects.filter(user=self.inviter, source=f"ref_bonus:{self.friend.pk}", order__isnull=True).exists())
        second = self.order(self.friend, items=[(self.b, 1)])
        self.assertEqual(second.discount_kzt, 0)  # welcome coupon used up

    def test_referral_rules(self):
        self.assertIsNone(loyalty.attach_referral(self.friend, f"ref_{self.inviter.pk}", is_new=False))  # old account
        self.assertIsNone(loyalty.attach_referral(self.friend, f"ref_{self.friend.pk}", is_new=True))  # self
        self.assertIsNone(loyalty.attach_referral(self.friend, "ref_999999", is_new=True))
        self.assertIsNone(loyalty.profile(self.friend).referred_by)

    def test_cancel_returns_coupon_and_wallet(self):
        loyalty.credit(self.inviter, 500, WalletEntry.Kind.PRIZE, note="приз")
        Coupon.objects.create(user=self.inviter, percent=5, source="tier:x:1")
        order = self.order(self.inviter, items=[(self.a, 1)], use_wallet=True)
        self.assertEqual((order.discount_kzt, order.wallet_kzt, order.amount_kzt), (50, 500, 450))
        self.assertEqual(loyalty.balance(self.inviter), 0)
        services.transition(order, S.CANCELLED, role="customer", actor=self.inviter)
        self.assertEqual(loyalty.balance(self.inviter), 500)
        self.assertIsNotNone(loyalty.best_coupon(self.inviter))
        with self.assertRaises(ValidationError):
            WalletEntry.objects.filter(user=self.inviter).delete()

    def test_full_wallet_payment_is_paid_at_once(self):
        loyalty.credit(self.inviter, 5000, WalletEntry.Kind.PRIZE)
        order = self.order(self.inviter, items=[(self.a, 2)], use_wallet=True)
        self.assertEqual((order.amount_kzt, order.wallet_kzt, order.status), (0, 2000, S.PAID))
        self.assertEqual(loyalty.balance(self.inviter), 3000)
        services.transition(order, S.REFUNDED, actor=self.staff, note="тест")
        self.assertEqual(loyalty.balance(self.inviter), 5000)

    def test_system_cannot_mark_kaspi_order_paid(self):
        order = self.order(self.inviter)
        with self.assertRaises(ValidationError):
            services.transition(order, S.PAID, role="system", note="Без оплаты: x")

    def test_monthly_tiers_give_one_coupon_per_threshold_biggest_first(self):
        s = StoreSettings.load()
        s.tiers = "1000=3,3000=5"
        s.save()
        deliver(self.order(self.inviter, items=[(self.a, 1)]), self.staff)
        self.assertEqual([c.percent for c in loyalty.coupons(self.inviter)], [3])
        deliver(self.order(self.inviter, items=[(self.b, 1)]), self.staff)  # 3% coupon used here, spend now 1000+1940
        deliver(self.order(self.inviter, items=[(self.a, 1)]), self.staff)  # crosses 3000
        self.assertEqual([c.percent for c in loyalty.coupons(self.inviter)], [5])
        self.assertEqual(Coupon.objects.filter(user=self.inviter).count(), 2)

    def test_leaderboard_and_names(self):
        deliver(self.order(self.friend, items=[(self.b, 1)]), self.staff)
        top = loyalty.leaderboard()
        self.assertEqual(top[0][0].pk, self.friend.pk)
        self.assertEqual(loyalty.display_name(self.friend), "Дру***")
        self.assertEqual(loyalty.display_name(self.friend, hidden=True), "Д***")

    def test_parse_tiers_ignores_garbage(self):
        self.assertEqual(loyalty.parse_tiers("5000=5, x=1, 1000=3,2000=0"), [(1000, 3), (5000, 5)])


class WalletAdminTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.root = User.objects.create(username="root", is_staff=True, is_superuser=True)
        from django.contrib.auth.models import Group
        self.root.groups.add(Group.objects.get_or_create(name="store_operator")[0])
        self.buyer = User.objects.create(username="b")
        p = Product.objects.create(code="x", base=1, price_kzt=100)
        services.create_order(user=self.root, items=[(p, 1)], game_id="1", zone_id="2", channel=Order.Channel.ADMIN)
        Order.objects.update(user=self.buyer)

    def test_superuser_credits_prize_with_reason(self):
        from django.urls import reverse
        self.client.force_login(self.root)
        url = reverse("store_admin_customer_wallet", args=[self.buyer.pk])
        self.client.post(url, {"amount": "500", "note": "1 место", "kind": "prize"})
        self.client.post(url, {"amount": "-900", "note": "много"})  # would go negative
        self.client.post(url, {"amount": "100", "note": ""})  # no reason
        self.assertEqual(loyalty.balance(self.buyer), 500)
        r = self.client.get(reverse("store_admin_customer", args=[self.buyer.pk]))
        self.assertContains(r, "Кошелёк: 500 ₸")

    def test_settings_validate_tiers(self):
        from django.urls import reverse
        self.client.force_login(self.root)
        r = self.client.get(reverse("store_admin_settings"))
        self.assertContains(r, "Пороги")
