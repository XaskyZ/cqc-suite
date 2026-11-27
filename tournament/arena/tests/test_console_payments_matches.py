# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from arena.bracket import generate_bracket
from arena.console.tab_matches import revision
from arena.models import Match, Participant, Payment, Team, TelegramIdentity, Tournament


class ConsolePaymentsMatchesTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.staff = User.objects.create(username="organizer", is_staff=True)
        self.user = User.objects.create(username="plain")

    def fixture(self, count=4):
        starts = timezone.now() + timedelta(days=2)
        t = Tournament.objects.create(
            registration_open=True, terms_confirmed=True, rules="r", starts_at=starts,
            end_registration=starts - timedelta(hours=1), event_date=starts.date(), timezone_name="UTC",
            max_teams=16, roster_size=1, reserve_limit=0, reserves_pay=False,
            best_of=3, final_best_of=5, grand_final_reset=True)
        for n in range(count):
            u = get_user_model().objects.create(username=f"p{n}")
            TelegramIdentity.objects.create(user=u, telegram_id=10000 + u.pk)
            team = Team.objects.create(tournament=t, captain=u, name=f"Team {n}", contact="c",
                                       status=Team.Status.CONFIRMED, roster_checked_at=timezone.now(), roster_checked_by=self.staff)
            pl = Participant.objects.create(team=team, account=u, nickname=f"Nick{n}", game_id=str(u.pk), server_id="1", registration_confirmed=True)
            Payment.objects.create(participant=pl, status=Payment.Status.CONFIRMED,
                                   bank_reference=f"=BANK{n}",
                                   submitted_at=timezone.now() - timedelta(hours=3))
        return t

    def test_staff_only(self):
        for name in ("console_payments", "console_matches", "console_payments_export"):
            self.assertEqual(self.client.get(reverse(name)).status_code, 302)
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(reverse("console_matches")).status_code, 403)
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get(reverse("console_matches")).status_code, 200)

    def test_payment_filters_detail_and_csv(self):
        self.fixture()
        Payment.objects.filter(participant__nickname="Nick0").update(status=Payment.Status.REVIEW, bank_reference=None)
        self.client.force_login(self.staff)
        r = self.client.get(reverse("console_payments"), {"status": "review"})
        self.assertContains(r, "Nick0")
        self.assertNotContains(r, "Nick1")
        self.assertContains(r, "&gt; 2 ч")
        self.assertContains(self.client.get(reverse("console_payments"), {"q": "BANK2"}), "Nick2")
        payment = Payment.objects.get(participant__nickname="Nick0")
        self.assertContains(self.client.get(reverse("console_payments_detail", args=[payment.pk])), payment.code)
        csv_text = self.client.get(reverse("console_payments_export"), {"q": "BANK1"}).content.decode()
        self.assertIn("'=BANK1", csv_text)
        self.assertNotIn("Nick0", csv_text)

    def test_record_result_via_board_advances(self):
        t = self.fixture()
        generate_bracket(t, self.staff)
        self.client.force_login(self.staff)
        self.assertContains(self.client.get(reverse("console_matches")), "Готовы к старту")
        m = t.matches.filter(active=True, team_a__isnull=False, team_b__isnull=False, completed_at__isnull=True).first()
        self.client.post(reverse("console_matches"), {"action": "result", "match_id": m.pk, "score_a": 2, "score_b": 0, "revision": revision(m)})
        m.refresh_from_db()
        self.assertEqual(m.winner_id, m.team_a_id)
        nxt = Match.objects.filter(source_a=m).first() or Match.objects.filter(source_b=m).first()
        nxt.refresh_from_db()
        self.assertIn(m.winner_id, (nxt.team_a_id, nxt.team_b_id))

    def test_invalid_score_shows_error(self):
        t = self.fixture()
        generate_bracket(t, self.staff)
        self.client.force_login(self.staff)
        m = t.matches.filter(active=True, team_a__isnull=False, team_b__isnull=False, completed_at__isnull=True).first()
        r = self.client.post(reverse("console_matches"), {"action": "result", "match_id": m.pk, "score_a": 1, "score_b": 1, "revision": revision(m)}, follow=True)
        self.assertContains(r, "BO3")
        m.refresh_from_db()
        self.assertIsNone(m.winner_id)

    def test_bulk_schedule(self):
        t = self.fixture()
        generate_bracket(t, self.staff)
        self.client.force_login(self.staff)
        start = (t.starts_at + timedelta(days=1)).strftime("%Y-%m-%dT%H:%M")
        self.client.post(reverse("console_matches"), {"action": "bulk", "round": "upper:1", "start": start, "interval": 45})
        times = list(t.matches.filter(bracket="upper", round=1, active=True).order_by("index").values_list("scheduled_at", flat=True))
        self.assertTrue(all(times))
        self.assertEqual(times[1] - times[0], timedelta(minutes=45))

    def test_no_bracket_shows_generate(self):
        self.fixture()
        self.client.force_login(self.staff)
        r = self.client.get(reverse("console_matches"))
        self.assertContains(r, "Конструктор сетки")
        self.assertContains(r, 'name="teams"', count=4)

    def test_builder_takes_ticked_teams_in_seed_order_and_substitution_is_free(self):
        t = self.fixture()
        t.checkin_opens_at = timezone.now() - timedelta(hours=1)
        t.save(update_fields=["checkin_opens_at"])
        teams = list(Team.objects.order_by("pk"))
        self.client.force_login(self.user)
        self.assertEqual(self.client.post(reverse("console_matches"), {"action": "build"}).status_code, 403)
        self.client.force_login(self.staff)
        data = {"action": "build", "order": "manual", "teams": [str(x.pk) for x in teams[:3]],
                f"seed_{teams[0].pk}": "3", f"seed_{teams[1].pk}": "1", f"seed_{teams[2].pk}": "2"}
        self.client.post(reverse("console_matches"), data)
        first = Match.objects.get(key="W1-1")
        self.assertEqual((first.team_a_id, first.team_b_id), (teams[1].pk, None))
        second = Match.objects.get(key="W1-2")
        self.assertEqual({second.team_a_id, second.team_b_id}, {teams[2].pk, teams[0].pk})
        self.assertEqual(Team.objects.filter(checked_in_at__isnull=False).count(), 3)
        self.client.post(reverse("console_matches"), {"action": "substitute", "old_team": teams[1].pk, "new_team": teams[3].pk})
        self.assertFalse(Match.objects.filter(team_a=teams[1]).exists() or Match.objects.filter(winner=teams[1]).exists())
        self.assertTrue(Match.objects.filter(winner=teams[3], key="W1-1").exists())

    def test_builder_admits_submitted_team_with_unpaid_fees(self):
        self.fixture()
        team = Team.objects.order_by("pk").first()
        Team.objects.filter(pk=team.pk).update(status=Team.Status.PENDING, roster_checked_at=None, roster_checked_by=None)
        Payment.objects.filter(participant__team=team).update(status=Payment.Status.AWAITING, bank_reference=None, submitted_at=None)
        self.client.force_login(self.staff)
        self.client.post(reverse("console_matches"), {"action": "build", "admit": team.pk})
        team.refresh_from_db()
        self.assertEqual(team.status, Team.Status.CONFIRMED)
        self.assertEqual(Payment.objects.get(participant__team=team).status, Payment.Status.CONFIRMED)
