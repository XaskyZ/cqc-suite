# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
import json
import tempfile
from datetime import timedelta
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from league import lobby_games, services
from league.models import LeagueMatch, LobbyGame
from league.tests.test_services import make_league

User = get_user_model()
A, B = "a" * 24, "b" * 24
PLAYED = {"status": "result", "url": "", "isValidate": True, "isClosed": True,
          "battleData": {"win_camp": 2, "blue_camp_kill": 7, "red_camp_kill": 15, "players": [{"name": "x"}]}}


class LobbyGameTests(TestCase):
    def setUp(self):
        self.league, self.teams = make_league(2, legs=1)
        self.judge = User.objects.create(username="judge", is_staff=True)
        services.generate_schedule(self.league, self.judge)
        self.m = self.league.matches.select_related("home", "away").first()
        LeagueMatch.objects.filter(pk=self.m.pk).update(scheduled_at=timezone.now() - timedelta(minutes=30))

    def test_second_lobby_keeps_first_game_on_record(self):
        closed = {"status": "result", "url": "", "open": False, "win_camp": 1, "blue_kills": 0, "red_kills": 0}
        with mock.patch("arena.mlbb_lobby.create", side_effect=[A, B]), \
                mock.patch("arena.mlbb_lobby.current", return_value=closed), mock.patch("league.notify.to_users"):
            services.create_lobby(self.m, self.m.home.captain)
            self.m.refresh_from_db()
            services.create_lobby(self.m, self.m.home.captain)
        self.assertEqual(list(LobbyGame.objects.values_list("lobby_id", flat=True)), [A, B])

    def test_tick_refresh_stores_full_data_and_stops_polling_finished(self):
        LeagueMatch.objects.filter(pk=self.m.pk).update(mlbb_lobby_id=A)
        fetch = mock.Mock(return_value=PLAYED)
        self.assertEqual(lobby_games.refresh(fetch=fetch), 1)
        game = LobbyGame.objects.get(lobby_id=A)
        self.assertEqual((game.win_camp, game.blue_kills, game.red_kills, game.status), (2, 7, 15, "result"))
        self.assertEqual(game.raw["battleData"]["players"], [{"name": "x"}])
        self.assertEqual(lobby_games.refresh(fetch=fetch), 0)  # finished games are not fetched again
        self.client.force_login(self.judge)
        self.assertContains(self.client.get(reverse("console_league")), "Игра 1: победила красная сторона, киллы 7:15")

    def test_import_log_last_state_wins(self):
        lines = [{"at": "1", "match": self.m.pk, "lobby": A, "data": {"code": 0, "data": {"status": "room"}}},
                 {"at": "2", "match": self.m.pk, "lobby": A, "data": {"code": 0, "data": PLAYED}},
                 {"at": "3", "match": self.m.pk, "lobby": B, "data": {"error": "timeout"}},
                 {"at": "4", "match": 999999, "lobby": B, "data": {"code": 0, "data": PLAYED}}]
        with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False, encoding="utf-8") as fh:
            fh.write("\n".join(json.dumps(x) for x in lines) + "\nnot json\n")
        call_command("league_import_lobby_log", fh.name, stdout=mock.Mock())
        self.assertEqual(list(LobbyGame.objects.values_list("lobby_id", "status")), [(A, "result")])
