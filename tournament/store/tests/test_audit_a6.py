# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import TestCase
from django.urls import reverse

from store import services
from store.models import Order, Product


class MobileMarkupTests(TestCase):
    def setUp(self):
        U = get_user_model()
        self.op = U.objects.create(username="operator")
        self.op.groups.add(Group.objects.get_or_create(name="store_operator")[0])
        buyer = U.objects.create(username="buyer")
        product = Product.objects.create(code="d86", base=78, bonus=8, price_kzt=589, max_qty=5)
        services.create_order(user=buyer, product=product, quantity=1, game_id="111", zone_id="22",
                              nickname="n", channel=Order.Channel.ADMIN, actor=self.op)
        self.client.force_login(self.op)

    def test_orders_cards(self):
        html = self.client.get(reverse("store_admin_orders")).content.decode()
        self.assertIn("c-cards", html)
        for label in ("Код", "Пакет", "Сумма", "Статус"):
            self.assertIn(f'data-label="{label}"', html)
        self.assertIn("c-code", html)

    def test_payments_cards(self):
        resp = self.client.get(reverse("store_admin_payments"))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "c-kpis")
