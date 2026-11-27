# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
from datetime import timedelta
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.urls import reverse
from django.utils import timezone

from arena import checkin
from arena.bracket import generate_bracket
from arena.models import Match, Team
from django.test import TestCase
from arena.tests import test_brackets


class CheckinTests(TestCase):
    tournament_with_teams = test_brackets.IncompleteBracketTests.tournament_with_teams

    def setUp(self):
        self.staff = get_user_model().objects.create(username="organizer", is_staff=True)
        self.tournament, self.teams = self.tournament_with_teams(4)
        self.tournament.checkin_opens_at = timezone.now() - timedelta(minutes=5)
        self.tournament.save()
        self.team = self.teams[0]
        self.captain = self.team.captain

    def test_captain_check_in_idempotent(self):
        checkin.check_in(self.team, self.captain)
        first = Team.objects.get(pk=self.team.pk).checked_in_at
        self.assertIsNotNone(first)
        checkin.check_in(self.team, self.captain)
        self.assertEqual(Team.objects.get(pk=self.team.pk).checked_in_at, first)

    def test_other_user_denied_staff_allowed(self):
        stranger = get_user_model().objects.create(username="stranger")
        with self.assertRaises(PermissionDenied):
            checkin.check_in(self.team, stranger)
        checkin.check_in(self.team, self.staff)
        self.assertEqual(Team.objects.get(pk=self.team.pk).checked_in_by, self.staff)

    def test_window_and_status(self):
        self.tournament.checkin_opens_at = timezone.now() + timedelta(hours=1)
        self.tournament.save()
        with self.assertRaises(ValidationError):
            checkin.check_in(self.team, self.captain)
        self.tournament.checkin_opens_at = timezone.now() - timedelta(minutes=1)
        self.tournament.save()
        Team.objects.filter(pk=self.team.pk).update(status=Team.Status.PENDING)
        with self.assertRaises(ValidationError):
            checkin.check_in(self.team, self.captain)
        self.tournament.checkin_opens_at = None
        self.tournament.save()
        Team.objects.filter(pk=self.team.pk).update(status=Team.Status.CONFIRMED)
        with self.assertRaises(ValidationError):
            checkin.check_in(self.team, self.captain)

    def test_undo_staff_only(self):
        checkin.check_in(self.team, self.captain)
        with self.assertRaises(PermissionDenied):
            checkin.undo_check_in(self.team, self.captain)
        checkin.undo_check_in(self.team, self.staff)
        self.assertIsNone(Team.objects.get(pk=self.team.pk).checked_in_at)

    def test_generate_uses_only_checked_in_and_blocks_after(self):
        for team in self.teams[:3]:
            checkin.check_in(team, self.staff)
        generate_bracket(self.tournament, self.staff)
        used = set(Match.objects.filter(tournament=self.tournament, bracket="upper", round=1)
                   .values_list("team_a_id", "team_b_id"))
        ids = {i for pair in used for i in pair if i}
        self.assertEqual(ids, {t.pk for t in self.teams[:3]})
        with self.assertRaises(ValidationError):
            checkin.check_in(self.teams[3], self.staff)
        with self.assertRaises(ValidationError):
            checkin.undo_check_in(self.teams[0], self.staff)

    def test_generate_needs_two_checked_in(self):
        checkin.check_in(self.team, self.staff)
        with self.assertRaises(ValidationError):
            generate_bracket(self.tournament, self.staff)

    def test_without_checkin_all_confirmed_used(self):
        self.tournament.checkin_opens_at = None
        self.tournament.save()
        generate_bracket(self.tournament, self.staff)
        self.assertEqual(Match.objects.filter(tournament=self.tournament, bracket="upper", round=1).count(), 2)

    def test_draw_patched_and_shuffles(self):
        for team in self.teams:
            checkin.check_in(team, self.staff)
        with mock.patch("arena.bracket._draw", side_effect=lambda t: list(reversed(list(t)))):
            generate_bracket(self.tournament, self.staff)
        first = Match.objects.get(tournament=self.tournament, key="W1-1")
        self.assertEqual(first.team_a_id, self.teams[3].pk)
        from arena.bracket import _draw
        self.assertEqual(sorted(_draw(range(10))), list(range(10)))

    def test_views(self):
        self.client.force_login(self.captain)
        self.assertEqual(self.client.post(reverse("team_checkin", args=[self.team.pk])).status_code, 302)
        self.assertIsNotNone(Team.objects.get(pk=self.team.pk).checked_in_at)
        self.assertContains(self.client.get(reverse("captain")), "Чек-ин пройден")
        self.client.force_login(self.staff)
        self.assertContains(self.client.get(reverse("organizer")), "Прошли чек-ин: 1 из 4")
        self.client.post(reverse("team_checkin_staff", args=[self.team.pk]), {"action": "undo"})
        self.assertIsNone(Team.objects.get(pk=self.team.pk).checked_in_at)



class TeamCsvExportTests(TestCase):
    def test_admin_exports_selected_teams(self):
        from django.contrib.auth import get_user_model
        from arena.models import Participant, Team, Tournament
        staff = get_user_model().objects.create_superuser('boss', 'b@example.com', 'x')
        captain = get_user_model().objects.create(username='cap')
        tournament = Tournament.objects.create()
        team = Team.objects.create(tournament=tournament, captain=captain, name='=Alpha', contact='tg', status=Team.Status.CONFIRMED)
        Participant.objects.create(team=team, account=captain, nickname='Nick', game_id='123', server_id='45')
        self.client.force_login(staff)
        response = self.client.post('/admin/arena/team/', {'action': 'export_csv', '_selected_action': [team.pk]})
        self.assertEqual(response.status_code, 200)
        body = response.content.decode('utf-8-sig')
        self.assertIn("'=Alpha", body)
        self.assertIn('Nick;123;45', body)
