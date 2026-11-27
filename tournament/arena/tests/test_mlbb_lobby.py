# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings
from django.urls import reverse

from arena import mlbb_lobby
from arena.bracket import generate_bracket
from arena.tests import test_brackets as bracket_fixture

LOBBY = "6af59ee0292f5c4430f5feb4"
LINK = "https://s.mobilelegends.com/abc"


def state(status="create", open_=True, url=LINK):
    return {"status": status, "url": url, "open": open_, "win_camp": 0, "blue_kills": 0, "red_kills": 0}


@override_settings(DEMO_MODE=True, PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class MlbbLobbyTests(TestCase):
    def setUp(self):
        users = get_user_model()
        self.staff = users.objects.create_user('lobby-judge', is_staff=True)
        self.outsider = users.objects.create_user('lobby-outsider')
        self.tournament, self.teams = bracket_fixture.IncompleteBracketTests.tournament_with_teams(self, 4)
        generate_bracket(self.tournament, self.staff)
        self.match = self.tournament.matches.get(key='W1-1')
        self.captain = self.match.team_a.captain

    def test_captain_creates_and_members_open(self):
        create_url = reverse('match_lobby_create', args=[self.match.pk])
        open_url = reverse('match_lobby_open', args=[self.match.pk])
        self.client.force_login(self.outsider)
        self.assertEqual(self.client.post(create_url).status_code, 403)
        self.assertEqual(self.client.get(open_url).status_code, 403)
        self.client.force_login(self.captain)
        with mock.patch.object(mlbb_lobby, 'create', return_value=LOBBY) as create, \
                mock.patch.object(mlbb_lobby, 'current', return_value=state()):
            self.client.post(create_url)
            self.match.refresh_from_db()
            self.assertEqual(self.match.mlbb_lobby_id, LOBBY)
            self.client.post(create_url)  # an unplayed lobby is reused
            self.assertEqual(create.call_count, 1)
            self.assertContains(self.client.get(reverse('match_detail', args=[self.match.pk])), 'Войти в лобби')
            response = self.client.get(open_url)
            self.assertEqual((response.status_code, response['Location']), (302, LINK))
        with mock.patch.object(mlbb_lobby, 'current', return_value=state('result')):
            self.assertIn(reverse('match_detail', args=[self.match.pk]), self.client.get(open_url)['Location'])
            with mock.patch.object(mlbb_lobby, 'create', return_value='b' * 24):
                self.client.post(create_url)
        self.match.refresh_from_db()
        self.assertEqual(self.match.mlbb_lobby_id, 'b' * 24)

    def test_service_failure_keeps_page_working(self):
        self.client.force_login(self.staff)
        with mock.patch.object(mlbb_lobby, '_call', side_effect=ValidationError(mlbb_lobby.UNAVAILABLE)):
            self.client.post(reverse('match_lobby_create', args=[self.match.pk]))
            self.match.refresh_from_db()
            self.assertEqual(self.match.mlbb_lobby_id, '')
            self.match.mlbb_lobby_id = LOBBY
            self.match.save(update_fields=['mlbb_lobby_id'])
            self.assertEqual(self.client.get(reverse('match_detail', args=[self.match.pk])).status_code, 200)

    def test_answers_are_validated(self):
        with mock.patch.object(mlbb_lobby, '_call', return_value={"_id": "not-an-id"}):
            with self.assertRaises(ValidationError):
                mlbb_lobby.create("x")
        with mock.patch.object(mlbb_lobby, '_call', return_value={"url": "https://evil.example/x", "status": "create", "isValidate": True}):
            self.assertEqual(mlbb_lobby.current(LOBBY)["url"], "")
