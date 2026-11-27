# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from arena.models import Participant, Payment, Team, TelegramIdentity
from arena.tests import test_brackets


class ConsoleTeamsPlayersTests(TestCase):
    tournament_with_teams = test_brackets.IncompleteBracketTests.tournament_with_teams

    def setUp(self):
        self.staff = get_user_model().objects.create(username="org", is_staff=True)
        self.user = get_user_model().objects.create(username="plain")
        self.tournament, self.teams = self.tournament_with_teams(3)
        self.tournament.checkin_opens_at = timezone.now() - timedelta(minutes=5)
        self.tournament.save()
        self.client.force_login(self.staff)

    def test_non_staff_forbidden(self):
        self.client.force_login(self.user)
        for url in (reverse("console_teams"), reverse("console_players"), reverse("console_teams_detail", args=[self.teams[0].pk])):
            self.assertEqual(self.client.get(url).status_code, 403)
        self.assertEqual(self.client.post(reverse("console_teams_bulk"), {"action": "export"}).status_code, 403)

    def test_teams_list_filters_and_detail(self):
        Team.objects.filter(pk=self.teams[0].pk).update(status=Team.Status.PENDING)
        r = self.client.get(reverse("console_teams"), {"status": "pending"})
        self.assertContains(r, "Team 0")
        self.assertNotContains(r, "Team 1")
        self.assertContains(self.client.get(reverse("console_teams"), {"q": "Team 2", "sort": "name"}), "Team 2")
        self.assertContains(self.client.get(reverse("console_teams"), {"checkin": "no", "payment": "complete"}), "Team 1")
        d = self.client.get(reverse("console_teams_detail", args=[self.teams[1].pk]))
        self.assertContains(d, "Player 1")
        self.assertNotContains(d, str(Participant.objects.get(nickname="Player 1").token))

    def test_pagination(self):
        user = get_user_model().objects.create(username="bulk")
        for i in range(30):
            Team.objects.create(tournament=self.tournament, captain=get_user_model().objects.create(username=f"c{i}"), name=f"Extra {i:02}", contact="x")
        r = self.client.get(reverse("console_teams"), {"sort": "name"})
        self.assertEqual(len(r.context["teams"]), 25)
        self.assertEqual(len(self.client.get(reverse("console_teams"), {"sort": "name", "page": 2}).context["teams"]), 8)

    def test_confirm_and_checkin_actions(self):
        team = self.teams[0]
        Team.objects.filter(pk=team.pk).update(status=Team.Status.PENDING)
        self.client.post(reverse("console_teams_action", args=[team.pk]), {"action": "confirm"})
        self.assertEqual(Team.objects.get(pk=team.pk).status, Team.Status.CONFIRMED)
        self.client.post(reverse("console_teams_action", args=[team.pk]), {"action": "checkin"})
        self.assertIsNotNone(Team.objects.get(pk=team.pk).checked_in_at)
        self.client.post(reverse("console_teams_action", args=[team.pk]), {"action": "undo_checkin"})
        self.assertIsNone(Team.objects.get(pk=team.pk).checked_in_at)

    def test_reject_requires_reason_and_bulk(self):
        team = self.teams[1]
        self.client.post(reverse("console_teams_action", args=[team.pk]), {"action": "reject", "reason": ""})
        self.assertEqual(Team.objects.get(pk=team.pk).status, Team.Status.CONFIRMED)
        self.client.post(reverse("console_teams_action", args=[team.pk]), {"action": "reject", "reason": "дубль"})
        self.assertEqual(Team.objects.get(pk=team.pk).status, Team.Status.REJECTED)
        ids = [self.teams[0].pk, self.teams[2].pk]
        self.client.post(reverse("console_teams_bulk"), {"action": "checkin", "ids": ids})
        self.assertEqual(Team.objects.filter(checked_in_at__isnull=False).count(), 2)

    def test_csv_export_escapes_formulas(self):
        Team.objects.filter(pk=self.teams[0].pk).update(name="=HYPERLINK(1)")
        r = self.client.post(reverse("console_teams_bulk"), {"action": "export", "ids": [t.pk for t in self.teams]})
        body = r.content.decode("utf-8-sig")
        self.assertIn("'=HYPERLINK(1)", body)
        self.assertIn("Player 1", body)
        self.assertEqual(len(body.strip().splitlines()), 4)

    def test_players_filters_and_csv(self):
        Participant.objects.filter(nickname="Player 0").update(nickname="=cmd")
        r = self.client.get(reverse("console_players"), {"q": "Player 1"})
        self.assertContains(r, "Player 1")
        self.assertNotContains(r, "Player 2")
        csv_r = self.client.get(reverse("console_players"), {"export": "csv", "payment": "confirmed"})
        body = csv_r.content.decode("utf-8-sig")
        self.assertIn("'=cmd", body)
        self.assertEqual(len(body.strip().splitlines()), 4)
        self.assertEqual(len(self.client.get(reverse("console_players"), {"active": "no"}).context["players"]), 0)

    def test_duplicates_detected(self):
        a, b = self.teams[0], self.teams[1]
        p0 = Participant.objects.get(team=a)
        Participant.objects.create(team=b, nickname="player 0", game_id=p0.game_id, server_id="2", active=False)
        shared = p0.account
        Participant.objects.create(team=b, account=shared, nickname="Zed", game_id="777", server_id="1", is_reserve=True)
        r = self.client.get(reverse("console_players"))
        dups = r.context["dups"]
        self.assertEqual(len(dups["game_id"]), 1)
        self.assertEqual(len(dups["nickname"]), 1)
        self.assertEqual(len(dups["telegram"]), 1)
        self.assertContains(r, "Возможные дубли")
