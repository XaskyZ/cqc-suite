# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
"""Rehearsal of the 10–15.11 tech-test week through the organizer console:
open registration -> 8 admitted teams -> check-in -> export all -> draw -> 7 single-elimination results."""
from arena.console.tab_matches import revision
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from arena.models import Match, Participant, Payment, Team, TelegramIdentity, Tournament


class TechWeekRehearsalTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.org = User.objects.create(username="dmitry", is_staff=True)
        starts = timezone.now() + timedelta(days=2)
        self.t = Tournament.objects.create(
            title="CQC · Технический турнир", rules="Тестовые правила", timezone_name="UTC",
            starts_at=starts, end_registration=starts - timedelta(hours=19), event_date=starts.date(),
            checkin_opens_at=timezone.now() - timedelta(minutes=1), max_teams=8, roster_size=1,
            reserve_limit=0, reserves_pay=False, bracket_format=Tournament.Format.SINGLE,
            best_of=1, final_best_of=3, grand_final_reset=None, terms_confirmed=True,
        )
        self.client.force_login(self.org)

    def _team(self, n):
        User = get_user_model()
        user = User.objects.create(username=f"cap{n}")
        TelegramIdentity.objects.create(user=user, telegram_id=50000 + n)
        team = Team.objects.create(tournament=self.t, captain=user, name=f"Stack {n}", contact="tg",
                                   status=Team.Status.CONFIRMED, roster_checked_at=timezone.now(), roster_checked_by=self.org)
        p = Participant.objects.create(team=team, account=user, nickname=f"P{n}", game_id=str(900 + n), server_id="1",
                                       registration_confirmed=True)
        Payment.objects.create(participant=p, status=Payment.Status.CONFIRMED, bank_reference=f"K-{n}")
        return team

    def test_full_week(self):
        # 11.11 12:00 — open registration from the console (fields incl. timezone are on the tab)
        page = self.client.get(reverse("console_tournament"))
        self.assertContains(page, 'name="timezone_name"')
        self.client.post(reverse("console_tournament_action"), {"action": "open_registration"})
        self.t.refresh_from_db()
        self.assertTrue(self.t.registration_open)

        teams = [self._team(n) for n in range(8)]
        # 13.11 — check-in all 8 via bulk action
        self.client.post(reverse("console_teams_bulk"), {"action": "checkin", "ids": [t.pk for t in teams]})
        self.assertEqual(Team.objects.filter(checked_in_at__isnull=False).count(), 8)
        # 20:00 — export ALL teams (not just a selected page)
        csv = self.client.get(reverse("console_teams"), {"export": "csv"})
        self.assertEqual(csv.status_code, 200)
        body = csv.content.decode("utf-8-sig")
        self.assertTrue(all(f"Stack {n}" in body for n in range(8)))

        # 20:30 — draw from the console: page shows counts, form requires confirmation, returns to console
        board = self.client.get(reverse("console_matches"))
        self.assertContains(board, 'Конструктор сетки')
        refused = self.client.post(reverse("generate_bracket"), {"from": "console"})
        self.assertRedirects(refused, reverse("console_matches"), fetch_redirect_response=False)
        self.assertFalse(Match.objects.exists())
        done = self.client.post(reverse("generate_bracket"), {"from": "console", "confirm_generate": "on"})
        self.assertRedirects(done, reverse("console_matches"), fetch_redirect_response=False)
        self.assertEqual(Match.objects.count(), 7)

        # 14.11 — enter all results from the console board until the final is decided
        for _ in range(7):
            match = Match.objects.filter(active=True, completed_at__isnull=True, team_a__isnull=False,
                                         team_b__isnull=False).order_by("round", "index", "pk").first()
            need = match.best_of // 2 + 1
            self.client.post(reverse("console_matches"), {"action": "result", "match_id": match.pk,
                                                          "score_a": need, "score_b": 0,
                                                          "revision": revision(match)})
        final = Match.objects.get(key="F1")
        self.assertIsNotNone(final.winner_id)
        self.assertFalse(Match.objects.filter(completed_at__isnull=True).exists())
        bracket_page = self.client.get(reverse("bracket"))
        self.assertContains(bracket_page, "1/4 финала")
        self.assertContains(bracket_page, "Финал")
