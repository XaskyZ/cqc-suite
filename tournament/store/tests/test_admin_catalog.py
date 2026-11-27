# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from store import services
from store.admin_catalog import scale_price
from store.models import Product, StoreSettings


def mk(**kw):
    d = dict(code="d86", base=78, bonus=8, price_kzt=589, max_qty=5)
    d.update(kw)
    return Product.objects.create(**d)


def data(**kw):
    d = dict(code="x1", kind="diamonds", title_ru="X", title_kz="", base=10, bonus=0, price_kzt=100,
             cost_coins="", max_qty=5, tag="", detail="", supplier_label="", sort=100, active="on")
    d.update(kw)
    return d


class CatalogAdminTests(TestCase):
    def setUp(self):
        U = get_user_model()
        self.staff = U.objects.create(username="adm", is_staff=True)
        self.staff.groups.add(__import__("django.contrib.auth.models", fromlist=["Group"]).Group.objects.get_or_create(name="store_operator")[0])
        self.su = U.objects.create(username="su", is_staff=True, is_superuser=True); __import__("store.access", fromlist=["x"]).operator_group().user_set.add(self.su)
        self.buyer = U.objects.create(username="b")
        self.client.force_login(self.staff)

    def test_non_staff_403(self):
        self.client.force_login(self.buyer)
        self.assertEqual(self.client.get(reverse("store_admin_catalog")).status_code, 403)
        self.assertEqual(self.client.post(reverse("store_admin_catalog_bulk"), {}).status_code, 403)

    def test_crud(self):
        r = self.client.post(reverse("store_admin_product_new"), data())
        self.assertEqual(r.status_code, 302)
        p = Product.objects.get(code="x1")
        r = self.client.post(reverse("store_admin_product_edit", args=[p.pk]), data(price_kzt=150))
        self.assertEqual(r.status_code, 302)
        p.refresh_from_db()
        self.assertEqual(p.price_kzt, 150)
        self.assertEqual(self.client.get(reverse("store_admin_catalog")).status_code, 200)
        self.assertEqual(self.client.post(reverse("store_admin_product_new"), data(code="x2", price_kzt=0)).status_code, 400)
        self.assertEqual(self.client.post(reverse("store_admin_product_new"), data(code="x3", max_qty=51)).status_code, 400)
        self.assertEqual(self.client.post(reverse("store_admin_product_new"), data()).status_code, 400)  # dup code
        self.assertEqual(self.client.post(reverse("store_admin_product_delete", args=[p.pk])).status_code, 403)
        self.client.force_login(self.su)
        self.client.post(reverse("store_admin_product_delete", args=[p.pk]))
        self.assertFalse(Product.objects.filter(pk=p.pk).exists())

    def test_code_lock_and_no_delete_when_ordered(self):
        p = mk()
        StoreSettings.objects.update_or_create(pk=1, defaults={"public_enabled": True})
        services.create_order(user=self.buyer, product=p, quantity=1, game_id="1", zone_id="2")
        self.client.post(reverse("store_admin_product_edit", args=[p.pk]),
                         data(code="zzz", kind="bonus", price_kzt=600))
        p.refresh_from_db()
        self.assertEqual((p.code, p.kind, p.price_kzt), ("d86", "diamonds", 600))
        self.client.force_login(self.su)
        self.client.post(reverse("store_admin_product_delete", args=[p.pk]))
        self.assertTrue(Product.objects.filter(pk=p.pk).exists())

    def test_bulk(self):
        a, b = mk(code="a", price_kzt=589), mk(code="b", price_kzt=374)
        url = reverse("store_admin_catalog_bulk")
        r = self.client.post(url, {"action": "percent", "pct": "10", "ids": [a.pk, b.pk]})
        self.assertEqual(r.status_code, 200)
        a.refresh_from_db()
        self.assertEqual(a.price_kzt, 589)  # preview only
        self.client.post(url, {"action": "percent", "pct": "10", "confirm": "1", "ids": [a.pk, b.pk]})
        a.refresh_from_db()
        b.refresh_from_db()
        self.assertEqual((a.price_kzt, b.price_kzt), (648, 411))  # 647.9, 411.4
        self.assertEqual(scale_price(5, 10), 6)
        self.client.post(url, {"action": "deactivate", "ids": [a.pk]})
        a.refresh_from_db()
        self.assertFalse(a.active)
        self.client.post(url, {"action": "sort", "sort": "7", "ids": [a.pk, b.pk]})
        self.assertEqual(Product.objects.filter(sort=7).count(), 2)

    def test_seed_idempotent(self):
        call_command("store_seed", verbosity=0)
        call_command("store_seed", verbosity=0)
        self.assertEqual(Product.objects.count(), 13)
        Product.objects.filter(code="d86").update(price_kzt=1)
        call_command("store_seed", verbosity=0)
        self.assertEqual(Product.objects.get(code="d86").price_kzt, 1)
        call_command("store_seed", "--update-prices", verbosity=0)
        self.assertEqual(Product.objects.get(code="d86").price_kzt, 589)
