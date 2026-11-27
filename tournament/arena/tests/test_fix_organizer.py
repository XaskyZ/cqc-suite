# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
import uuid
from datetime import timedelta

from django.contrib.admin.models import LogEntry
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from arena import bracket, match_services
from arena.console.tab_matches import revision
from arena.models import Match, MatchReport, Participant, Payment, Team, TelegramIdentity, Tournament
from arena.notification_models import Notification

User = get_user_model()


class Base(TestCase):
    def setUp(self):
        self.staff = User.objects.create(username="org", is_staff=True)
        self.root = User.objects.create(username="root", is_staff=True, is_superuser=True)
        starts = timezone.now() + timedelta(days=2)
        self.t = Tournament.objects.create(
            registration_open=True, terms_confirmed=True, rules="r", starts_at=starts,
            end_registration=starts - timedelta(hours=1), event_date=starts.date(), timezone_name="UTC",
            max_teams=16, roster_size=1, reserve_limit=0, reserves_pay=False,
            best_of=3, final_best_of=3, bracket_format=Tournament.Format.SINGLE)
        self.teams = [self.team(n) for n in range(5)]

    def team(self, n):
        u = User.objects.create(username=f"p{n}")
        TelegramIdentity.objects.create(user=u, telegram_id=10000 + u.pk)
        team = Team.objects.create(tournament=self.t, captain=u, name=f"Team {n}", contact="c", status=Team.Status.CONFIRMED,
                                   roster_checked_at=timezone.now(), roster_checked_by=self.staff)
        pl = Participant.objects.create(team=team, account=u, nickname=f"Nick{n}", game_id=str(u.pk), server_id="1", registration_confirmed=True)
        Payment.objects.create(participant=pl, status=Payment.Status.CONFIRMED, bank_reference=f"B{n}", submitted_at=timezone.now())
        return team

    def generate(self):
        spare = self.teams[-1]
        Team.objects.filter(pk=spare.pk).update(status=Team.Status.DRAFT)
        bracket.generate_bracket(self.t, self.staff)
        Team.objects.filter(pk=spare.pk).update(status=Team.Status.CONFIRMED)
        spare.refresh_from_db()
        return spare

    def first(self):
        return self.t.matches.filter(round=1, team_a__isnull=False, team_b__isnull=False).order_by("pk").first()


class ResetReplaceTests(Base):
    def test_reset_allowed_and_logged(self):
        self.generate()
        count = bracket.reset_bracket(self.t, self.staff, "тест")
        self.assertGreater(count, 0)
        self.assertFalse(self.t.matches.exists())
        self.assertTrue(LogEntry.objects.filter(change_message__contains="Сброс сетки").exists())

    def test_reset_requires_reason_and_staff(self):
        self.generate()
        with self.assertRaises(ValidationError):
            bracket.reset_bracket(self.t, self.staff, " ")
        with self.assertRaises(Exception):
            bracket.reset_bracket(self.t, User.objects.create(username="x"), "r")
        self.assertTrue(self.t.matches.exists())

    def test_reset_refused_when_played(self):
        self.generate()
        bracket.record_result(self.first(), 2, 0, self.staff)
        with self.assertRaises(ValidationError):
            bracket.reset_bracket(self.t, self.staff, "r")

    def test_reset_refused_with_report(self):
        self.generate()
        m = self.first()
        MatchReport.objects.create(match=m, team=m.team_a, submitted_by=m.team_a.captain, kind="dispute", message="x")
        with self.assertRaises(ValidationError):
            bracket.reset_bracket(self.t, self.staff, "r")

    def test_replace_team(self):
        spare = self.generate()
        m = self.first()
        bracket.replace_team(m, m.team_a_id, spare, self.staff, "заболел")
        m.refresh_from_db()
        self.assertEqual(m.team_a_id, spare.pk)
        self.assertTrue(m.audits.filter(action="replace_team", reason="заболел").exists())
        with self.assertRaises(ValidationError):  # already in bracket
            bracket.replace_team(m, m.team_b_id, spare, self.staff, "r")

    def test_replace_refused_after_start(self):
        spare = self.generate()
        m = self.first()
        Match.objects.filter(pk=m.pk).update(started_at=timezone.now())
        m.refresh_from_db()
        with self.assertRaises(ValidationError):
            bracket.replace_team(m, m.team_a_id, spare, self.staff, "r")

    def test_replace_requires_confirmed(self):
        spare = self.generate()
        Team.objects.filter(pk=spare.pk).update(status=Team.Status.DRAFT)
        spare.refresh_from_db()
        m = self.first()
        with self.assertRaises(ValidationError):
            bracket.replace_team(m, m.team_a_id, spare, self.staff, "r")


class ConsoleTests(Base):
    def setUp(self):
        super().setUp()
        self.generate()
        self.client.force_login(self.staff)
        self.url = reverse("console_matches")

    def test_report_accept_records_result(self):
        m = self.first()
        r = MatchReport.objects.create(match=m, team=m.team_a, submitted_by=m.team_a.captain, kind="result",
                                       message="win", reported_score_a=2, reported_score_b=1)
        self.assertContains(self.client.get(self.url), "Принять счёт")
        self.client.post(self.url, {"action": "report", "report_id": r.pk, "decision": "accept", "reason": "ок", "revision": revision(m)})
        m.refresh_from_db()
        r.refresh_from_db()
        self.assertEqual((m.score_a, m.score_b, m.winner_id), (2, 1, m.team_a_id))
        self.assertEqual(r.status, MatchReport.Status.RESOLVED)

    def test_stale_result_refused(self):
        m = self.first()
        rev = revision(m)
        match_services.update_match_details(m, self.staff, scheduled_at=timezone.now() + timedelta(days=3),
                                            ready_deadline=None, lobby_details="")
        self.client.post(self.url, {"action": "result", "match_id": m.pk, "score_a": 2, "score_b": 0, "revision": rev})
        m.refresh_from_db()
        self.assertIsNone(m.winner_id)

    def test_pending_report_blocks_result_unless_forced(self):
        m = self.first()
        MatchReport.objects.create(match=m, team=m.team_a, submitted_by=m.team_a.captain, kind="dispute", message="x")
        data = {"action": "result", "match_id": m.pk, "score_a": 2, "score_b": 0, "revision": revision(m)}
        self.client.post(self.url, data)
        m.refresh_from_db()
        self.assertIsNone(m.winner_id)
        self.client.post(self.url, {**data, "force": "on"})
        m.refresh_from_db()
        self.assertEqual(m.winner_id, m.team_a_id)

    def test_lobby_save_and_round(self):
        m = self.first()
        self.client.post(self.url, {"action": "lobby", "match_id": m.pk, "lobby_details": "Комната 123"})
        m.refresh_from_db()
        self.assertEqual(m.lobby_details, "Комната 123")
        self.client.post(self.url, {"action": "lobby_round", "round": "upper:1", "lobby_details": "Общая"})
        self.assertFalse(self.t.matches.filter(bracket="upper", round=1, active=True, completed_at__isnull=True).exclude(lobby_details="Общая").exists())

    def test_reset_via_console(self):
        self.client.post(self.url, {"action": "reset", "reason": "тест"})
        self.assertTrue(self.t.matches.exists())
        self.client.post(self.url, {"action": "reset", "reason": "тест", "confirm": "on"})
        self.assertFalse(self.t.matches.exists())

    def test_overview_link(self):
        m = self.first()
        MatchReport.objects.create(match=m, team=m.team_a, submitted_by=m.team_a.captain, kind="dispute", message="x")
        r = self.client.get(reverse("console_overview"))
        self.assertContains(r, reverse("console_matches") + "#reports")


class AnnouncementTests(Base):
    def post(self, user, audience="team"):
        self.client.force_login(user)
        return self.client.post(reverse("console_announcements"), {
            "audience": audience, "team": str(self.teams[0].pk), "title": "T", "body": "b", "path": "/schedule/",
            "action": "send", "token": str(uuid.uuid4())})

    def keys(self):
        return Notification.objects.values("event_key").distinct().count()

    def test_staff_cannot_broadcast_to_all(self):
        self.post(self.staff, "captains_confirmed")
        self.post(self.staff, "participants")
        self.assertEqual(Notification.objects.count(), 0)
        self.post(self.root, "captains_confirmed")
        self.assertEqual(Notification.objects.count(), 5)

    def test_staff_team_allowed_and_rate_limited(self):
        for _ in range(5):
            self.post(self.staff)
        self.assertEqual(self.keys(), 5)
        self.post(self.staff)
        self.assertEqual(self.keys(), 5)
        self.post(self.root)
        self.assertEqual(self.keys(), 6)
