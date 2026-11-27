# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from arena.console.tabs import SLUGS
from arena.models import Tournament


class ConsoleSkeletonTests(TestCase):
    def setUp(self):
        Tournament.objects.create()
        self.staff = get_user_model().objects.create(username="org", is_staff=True)
        self.user = get_user_model().objects.create(username="player")

    def test_every_tab_renders_for_staff(self):
        self.client.force_login(self.staff)
        self.assertRedirects(self.client.get("/console/"), reverse("console_overview"), fetch_redirect_response=False)
        for slug in SLUGS:
            response = self.client.get(reverse(f"console_{slug}"))
            self.assertEqual(response.status_code, 200, slug)
            self.assertContains(response, 'class="console-tabs"')

    def test_tabs_hidden_from_players_and_guests(self):
        for slug in SLUGS:
            self.assertEqual(self.client.get(reverse(f"console_{slug}")).status_code, 302)
        self.client.force_login(self.user)
        for slug in SLUGS:
            self.assertEqual(self.client.get(reverse(f"console_{slug}")).status_code, 403)
