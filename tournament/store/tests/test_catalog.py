# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from store.models import Product


class CatalogTests(TestCase):
    def setUp(self):
        U = get_user_model()
        self.staff = U.objects.create(username="adm", is_staff=True)
        self.staff.groups.add(__import__("django.contrib.auth.models", fromlist=["Group"]).Group.objects.get_or_create(name="store_operator")[0])
        self.user = U.objects.create(username="buyer")
        Product.objects.create(code="d86", kind="diamonds", base=78, bonus=8, price_kzt=589)
        Product.objects.create(code="b100", kind="bonus", base=50, bonus=50, price_kzt=374)
        Product.objects.create(code="hidden", kind="diamonds", base=1, bonus=0, price_kzt=1,
                               active=False, title_ru="СКРЫТЫЙ")

    def get(self, **params):
        self.client.force_login(self.staff)
        return self.client.get(reverse("store_home"), params)

    def test_staff_sees_active_only(self):
        r = self.get()
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "product=d86")
        self.assertNotContains(r, "СКРЫТЫЙ")
        self.assertNotContains(r, "product=hidden")

    def test_filter_by_kind(self):
        r = self.get(kind="bonus")
        self.assertContains(r, "product=b100")
        self.assertNotContains(r, "product=d86")

    def test_non_staff_forbidden(self):
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(reverse("store_home")).status_code, 403)
