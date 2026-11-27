# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from arena.models import Tournament


class ConsoleOverviewTournamentTests(TestCase):
    def setUp(self):
        self.t = Tournament.objects.create(timezone_name="Asia/Qyzylorda", rules="Правила")
        self.staff = get_user_model().objects.create(username="org", is_staff=True)
        self.user = get_user_model().objects.create(username="player")

    def payload(self, **over):
        data = {"title": "Новый", "description": "", "rules": "Правила", "prize_pool": "1000", "prize_note": "x",
                "event_date": "2026-11-14", "starts_at": "2026-11-14T15:00", "end_registration": "2026-11-13T12:00",
                "checkin_opens_at": "", "max_teams": "16", "bracket_format": "double", "best_of": "3",
                "final_best_of": "5", "grand_final_reset": "True", "kaspi_url": "https://pay.kaspi.kz/pay/abc",
                "timezone_name": "Asia/Qyzylorda", "roster_size": "5", "reserve_limit": "1", "reserves_pay": "True", "entry_fee_kzt": "2200", "series_plan": ""}
        data.update(over)
        return data

    def test_staff_views_and_non_staff_403(self):
        for name in ("console_overview", "console_tournament"):
            self.client.force_login(self.user)
            self.assertEqual(self.client.get(reverse(name)).status_code, 403)
            self.client.force_login(self.staff)
            self.assertEqual(self.client.get(reverse(name)).status_code, 200)

    def test_save_updates_fields_in_tournament_timezone(self):
        self.client.force_login(self.staff)
        r = self.client.post(reverse("console_tournament"), self.payload())
        self.assertEqual(r.status_code, 302)
        self.t.refresh_from_db()
        self.assertEqual(self.t.title, "Новый")
        self.assertEqual(self.t.starts_at.utcoffset().total_seconds(), 0)
        self.assertEqual(self.t.starts_at.hour, 10)  # 15:00 at UTC+5

    def test_invalid_dates_not_saved(self):
        self.client.force_login(self.staff)
        r = self.client.post(reverse("console_tournament"), self.payload(end_registration="2026-11-14T16:00"))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Регистрация должна завершаться до начала турнира")
        self.t.refresh_from_db()
        self.assertEqual(self.t.title, "CQC Tournament")

    def test_open_registration_refused_without_terms(self):
        self.client.force_login(self.staff)
        self.client.post(reverse("console_tournament_action"), {"action": "open_registration"})
        self.t.refresh_from_db()
        self.assertFalse(self.t.registration_open)

    def test_confirm_requires_checkbox_and_toggle_works(self):
        self.client.force_login(self.staff)
        url = reverse("console_tournament_action")
        self.client.post(url, {"action": "confirm_terms"})
        self.t.refresh_from_db()
        self.assertFalse(self.t.terms_confirmed)
        self.client.post(url, {"action": "confirm_terms", "confirm": "1"})
        self.t.refresh_from_db()
        self.assertTrue(self.t.terms_confirmed)
        self.client.post(url, {"action": "unconfirm_terms"})
        self.t.refresh_from_db()
        self.assertFalse(self.t.terms_confirmed)

    def test_registration_toggle_when_valid(self):
        from datetime import timedelta
        from django.utils import timezone
        now = timezone.now()
        Tournament.objects.filter(pk=self.t.pk).update(
            terms_confirmed=True, starts_at=now + timedelta(days=2), end_registration=now + timedelta(days=1),
            event_date=timezone.localtime(now + timedelta(days=2), __import__("zoneinfo").ZoneInfo("Asia/Qyzylorda")).date(),
            reserve_limit=2, reserves_pay=False, best_of=3, final_best_of=5, grand_final_reset=True)
        self.client.force_login(self.staff)
        url = reverse("console_tournament_action")
        self.client.post(url, {"action": "open_registration"})
        self.t.refresh_from_db()
        self.assertTrue(self.t.registration_open)
        self.client.post(url, {"action": "close_registration"})
        self.t.refresh_from_db()
        self.assertFalse(self.t.registration_open)
