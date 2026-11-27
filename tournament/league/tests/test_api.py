# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
import json
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from arena.models import DiscordIdentity, GameAccount
from league.identity import link_user
from league.models import BotIdentity, League, LeagueMatch, LeaguePlayer, LeagueTeam, MatchEvent, Season

TOKEN = "t" * 40
AUTH = {"HTTP_AUTHORIZATION": f"Bearer {TOKEN}"}


@override_settings(LEAGUE_API_TOKEN=TOKEN, PUBLIC_BASE_URL="https://cqc.kz")
class LeagueApiTests(TestCase):
    def setUp(self):
        self.league = League.objects.create(season=Season.objects.create(name="Сезон 1"), tier="A")
        self.a = LeagueTeam.objects.create(league=self.league, name="Alpha", captain_discord_id="111")
        self.b = LeagueTeam.objects.create(league=self.league, name="Beta")
        LeaguePlayer.objects.create(team=self.a, nickname="Nick", role="mid", discord_id="222")
        self.m = LeagueMatch.objects.create(league=self.league, tour=1, home=self.a, away=self.b,
                                            scheduled_at=timezone.now() + timedelta(days=1))

    def test_unauthorized(self):
        for name in ("league_api_state", "league_api_changes"):
            self.assertEqual(self.client.get(reverse(name)).status_code, 401)
            self.assertEqual(self.client.get(reverse(name), HTTP_AUTHORIZATION="Bearer wrong").status_code, 401)
        self.assertEqual(self.client.post(reverse("league_api_identity"), "{}", content_type="application/json").status_code, 401)

    @override_settings(LEAGUE_API_TOKEN="")
    def test_closed_without_configured_token(self):
        self.assertEqual(self.client.get(reverse("league_api_state"), HTTP_AUTHORIZATION="Bearer ").status_code, 401)

    def test_state_format(self):
        r = self.client.get(reverse("league_api_state"), **AUTH)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r["Cache-Control"].count("no-cache") + r["Cache-Control"].count("no-store") > 0, True)
        data = r.json()
        self.assertEqual(data["season"]["name"], "Сезон 1")
        league = data["leagues"][0]
        self.assertEqual(league["tier"], "A")
        self.assertEqual({t["team"] for t in league["table"]}, {"Alpha", "Beta"})
        alpha = next(t for t in league["teams"] if t["name"] == "Alpha")
        self.assertEqual(alpha["captain_discord_id"], "111")
        self.assertEqual(alpha["players"], [{"nickname": "Nick", "role": "mid", "discord_id": "222"}])
        self.assertEqual((alpha["withdrawn"], alpha["withdrawn_at"]), (False, None))
        LeagueTeam.objects.filter(pk=self.b.pk).update(withdrawn_at=timezone.now())
        beta = next(t for t in self.client.get(reverse("league_api_state"), **AUTH).json()["leagues"][0]["teams"] if t["name"] == "Beta")
        self.assertTrue(beta["withdrawn"])
        self.assertTrue(beta["withdrawn_at"])
        match = league["matches"][0]
        self.assertEqual((match["id"], match["tour"], match["status"]), (self.m.pk, 1, "scheduled"))
        self.assertTrue(match["scheduled_at"].endswith("Z"))
        self.assertEqual(match["url"], "https://cqc.kz/league/?tier=A")

    def test_changes_since(self):
        first = MatchEvent.objects.create(match=self.m, action="ready")
        r = self.client.get(reverse("league_api_changes"), **AUTH).json()
        self.assertEqual([e["id"] for e in r["events"]], [first.pk])
        since = r["next_since"]
        second = MatchEvent.objects.create(match=self.m, action="report")
        r = self.client.get(reverse("league_api_changes"), {"since": since}, **AUTH).json()
        self.assertEqual([e["action"] for e in r["events"]], ["report"])
        self.assertEqual(r["events"][0]["match"]["home"], "Alpha")
        self.assertEqual(r["events"][0]["id"], second.pk)
        self.assertEqual(self.client.get(reverse("league_api_changes"), {"since": "nope"}, **AUTH).status_code, 400)

    def _post(self, **data):
        body = {"discord_id": "333", "game_id": "12345678", "server_id": "2001", "nick": "Player"} | data
        return self.client.post(reverse("league_api_identity"), json.dumps(body), content_type="application/json", **AUTH)

    def test_identity_idempotent_and_applied_on_sign_in(self):
        self.assertEqual(self._post().json(), {"ok": True, "created": True, "applied": False})
        self.assertEqual(self._post().json()["created"], False)
        self.assertEqual(BotIdentity.objects.count(), 1)
        self.assertEqual(self._post(game_id="x").status_code, 400)
        user = get_user_model().objects.create(username="u")
        DiscordIdentity.objects.create(user=user, discord_id=333)
        link_user(user)  # what Discord sign-in calls
        account = GameAccount.objects.get(user=user)
        self.assertEqual((account.game_id, account.server_id, account.nickname), ("12345678", "2001", "Player"))

    def test_identity_applied_right_away_and_never_overwrites(self):
        user = get_user_model().objects.create(username="u")
        DiscordIdentity.objects.create(user=user, discord_id=333)
        self.assertTrue(self._post().json()["applied"])
        self.assertFalse(self._post(game_id="999").json()["applied"])  # the profile exists: not overwritten
        self.assertEqual(GameAccount.objects.get(user=user).game_id, "12345678")

    def test_identity_does_not_take_ids_of_another_profile(self):
        other = get_user_model().objects.create(username="o")
        GameAccount.objects.create(user=other, game_id="12345678", server_id="2001", nickname="Other")
        user = get_user_model().objects.create(username="u")
        DiscordIdentity.objects.create(user=user, discord_id=333)
        self.assertFalse(self._post().json()["applied"])
        self.assertFalse(GameAccount.objects.filter(user=user).exists())


@override_settings(LEAGUE_API_TOKEN=TOKEN, PUBLIC_BASE_URL="https://cqc.kz")
class JudgeApiTests(TestCase):
    def setUp(self):
        self.league = League.objects.create(season=Season.objects.create(name="Сезон 1"), tier="B")
        self.a = LeagueTeam.objects.create(league=self.league, name="Alpha")
        self.b = LeagueTeam.objects.create(league=self.league, name="Beta")
        self.m = LeagueMatch.objects.create(league=self.league, tour=1, home=self.a, away=self.b, scheduled_at=timezone.now())
        judge = get_user_model().objects.create(username="rusya", is_staff=True)
        DiscordIdentity.objects.create(user=judge, discord_id=555)
        fan = get_user_model().objects.create(username="fan")
        DiscordIdentity.objects.create(user=fan, discord_id=777)

    def post(self, auth=True, **data):
        body = {"match_id": self.m.pk, "actor_discord_id": "555", **data}
        return self.client.post(reverse("league_api_judge"), json.dumps(body), content_type="application/json",
                                **(AUTH if auth else {}))

    def test_requires_token_and_judge(self):
        self.assertEqual(self.post(auth=False, action="double_forfeit").status_code, 401)
        self.assertEqual(self.post(action="double_forfeit", actor_discord_id="777").status_code, 403)
        self.assertEqual(self.post(action="double_forfeit", actor_discord_id="999").status_code, 403)
        self.m.refresh_from_db()
        self.assertEqual(self.m.status, LeagueMatch.Status.SCHEDULED)

    def test_forfeit(self):
        r = self.post(action="forfeit", winner_team_id=self.b.pk, reason="не зашли в лобби за 10 минут")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["match"]["status"], "forfeit")
        self.m.refresh_from_db()
        self.assertEqual((self.m.score_home, self.m.score_away), (0, 2))
        self.assertTrue(MatchEvent.objects.filter(match=self.m, action="forfeit", actor__username="rusya").exists())

    def test_result_and_bad_score(self):
        self.assertEqual(self.post(action="result", score_home=2, score_away=2).status_code, 400)
        self.assertEqual(self.post(action="result", score_home="x", score_away=0).status_code, 400)
        r = self.post(action="result", score_home=1, score_away=1)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual((r.json()["match"]["score_home"], r.json()["match"]["score_away"]), (1, 1))

    def test_state_has_ready_and_lobby(self):
        self.m.ready_home_at = timezone.now()
        self.m.save(update_fields=["ready_home_at"])
        match = self.client.get(reverse("league_api_state"), **AUTH).json()["leagues"][0]["matches"][0]
        self.assertEqual((match["home_ready"], match["away_ready"], match["lobby"]), (True, False, False))
