# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
from django.contrib.admin.models import DELETION, LogEntry
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from arena.models import Match, Participant, Payment, Team
from arena.team_removal import blockers
from arena.tests import test_brackets


class TeamRemovalTests(TestCase):
    tournament_with_teams = test_brackets.IncompleteBracketTests.tournament_with_teams

    def setUp(self):
        self.staff = get_user_model().objects.create(username="organizer", is_staff=True)
        self.root = get_user_model().objects.create(username="root", is_staff=True, is_superuser=True)
        self.tournament, self.teams = self.tournament_with_teams(2)
        self.draft = self.teams[0]
        # a draft team whose only fee was never paid or touched
        Payment.objects.filter(participant__team=self.draft).update(status=Payment.Status.AWAITING, bank_reference=None)
        Team.objects.filter(pk=self.draft.pk).update(status=Team.Status.DRAFT)

    def post(self, team, user=None, **data):
        self.client.force_login(user or self.root)
        data.setdefault("reason", "дубль")
        return self.client.post(reverse("console_teams_delete", args=[team.pk]), data)

    def test_draft_team_without_payments_is_deleted_with_journal_copy(self):
        self.assertEqual(blockers(self.draft), [])
        r = self.post(self.draft)
        self.assertRedirects(r, reverse("console_teams"), fetch_redirect_response=False)
        self.assertFalse(Team.objects.filter(pk=self.draft.pk).exists())
        self.assertFalse(Participant.objects.filter(team_id=self.draft.pk).exists())
        entry = LogEntry.objects.get(action_flag=DELETION, object_id=str(self.draft.pk))
        self.assertIn("дубль", entry.change_message)
        self.assertIn('"model": "arena.participant"', entry.change_message)

    def test_reason_is_optional(self):
        self.post(self.draft, reason="")
        self.assertFalse(Team.objects.filter(pk=self.draft.pk).exists())
        self.assertIn("Удалено организатором", LogEntry.objects.get(action_flag=DELETION).change_message)

    def test_full_delete_of_played_paid_team(self):
        from arena.models import MatchReport, PaymentAudit
        paid = self.teams[1]
        other = self.teams[0]
        m = Match.objects.create(tournament=self.tournament, key="W1-1", bracket="upper", round=1, index=1, best_of=3,
                                 team_a=paid, team_b=other, winner=other)
        pay = Payment.objects.filter(participant__team=paid).first()
        PaymentAudit.objects.create(payment=pay, from_status="review", to_status="confirmed")
        self.post(paid)  # without the checkbox: refused
        self.assertTrue(Team.objects.filter(pk=paid.pk).exists())
        self.post(paid, force="on")
        self.assertFalse(Team.objects.filter(pk=paid.pk).exists())
        self.assertFalse(Payment.objects.filter(pk=pay.pk).exists())
        m.refresh_from_db()
        self.assertIsNone(m.team_a)
        self.assertEqual(m.winner_id, other.pk)  # the opponent's win stays
        self.assertEqual(m.team_a_label, paid.name)  # the bracket keeps the deleted team's name
        self.assertFalse(m.a_won)
        self.assertTrue(m.b_won)
        self.assertContains(self.client.get(reverse("bracket")), paid.name)
        self.assertIn("arena.payment", LogEntry.objects.get(action_flag=DELETION, object_id=str(paid.pk)).change_message)

    def test_deleted_winner_keeps_name_and_win(self):
        winner, other = self.teams[1], self.teams[0]
        m = Match.objects.create(tournament=self.tournament, key="W1-1", bracket="upper", round=1, index=1, best_of=3,
                                 team_a=winner, team_b=other, winner=winner, score_a=2, score_b=0)
        self.post(winner, force="on")
        m.refresh_from_db()
        self.assertIsNone(m.winner_id)
        self.assertEqual((m.team_a_label, m.winner_label), (winner.name, winner.name))
        self.assertTrue(m.a_won)
        self.assertFalse(m.b_won)

    def test_team_with_paid_fee_needs_the_checkbox(self):
        paid = self.teams[1]
        self.post(paid)
        self.assertTrue(Team.objects.filter(pk=paid.pk).exists())
        self.client.force_login(self.root)
        page = self.client.get(reverse("console_teams_detail", args=[paid.pk]))
        self.assertContains(page, "Удалить вместе с оплатами и матчами")

    def test_team_in_bracket_needs_the_checkbox(self):
        Match.objects.create(tournament=self.tournament, key="W1-1", bracket="upper", round=1, index=1, best_of=3, team_a=self.draft)
        self.post(self.draft)
        self.assertTrue(Team.objects.filter(pk=self.draft.pk).exists())

    def test_only_superuser(self):
        self.post(self.draft, user=self.staff, force="on")
        self.assertTrue(Team.objects.filter(pk=self.draft.pk).exists())

    def test_form_shown_to_superuser(self):
        self.client.force_login(self.root)
        self.assertContains(self.client.get(reverse("console_teams_detail", args=[self.draft.pk])), "Удалить команду")
