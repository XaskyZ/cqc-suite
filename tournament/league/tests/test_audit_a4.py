# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
import json
from datetime import timedelta
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from arena.models import DiscordIdentity
from arena.roles import manager_group
from league import board, services
from league.models import BoardLog, BoardPlayer, BoardSlot, BoardTeam, LeagueMatch, MatchEvent
from league.tests.test_services import make_league

User = get_user_model()
TOKEN = "t" * 40
AUTH = {"HTTP_AUTHORIZATION": f"Bearer {TOKEN}"}
OPEN = {"status": "create", "url": "https://s.mobilelegends.com/x", "open": True, "win_camp": 0, "blue_kills": 0, "red_kills": 0}


def player(nick, did):
    return BoardPlayer.objects.create(nick=nick, discord_id=did)


def set_captain(team, user):
    team.captain = user
    team.save(update_fields=["captain"])


class BoardCaptainTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create(username="adm", is_staff=True)
        self.old = BoardTeam.objects.create(key="old", name="Old")
        self.new = BoardTeam.objects.create(key="new", name="New")
        self.p1, self.p2 = player("P1", "10000001"), player("P2", "10000002")
        board._place(self.p1, self.old, "mid")
        board._place(self.p2, self.new, "mid")

    def test_swap_resets_displaced_captain_of_target(self):
        self.new.captain = self.p2
        self.new.save()
        board.move(self.admin, self.p1.pk, self.new.pk, "mid")  # p2 goes to Old, p1 to New
        self.new.refresh_from_db()
        self.assertIsNone(self.new.captain)
        self.assertTrue(BoardSlot.objects.filter(team=self.old, player=self.p2).exists())
        self.assertIn("капитан снят", BoardLog.objects.latest("pk").text)

    def test_swap_resets_both_captains(self):
        self.old.captain, self.new.captain = self.p1, self.p2
        self.old.save()
        self.new.save()
        board.move(self.admin, self.p1.pk, self.new.pk, "mid")
        self.old.refresh_from_db()
        self.new.refresh_from_db()
        self.assertIsNone(self.old.captain)
        self.assertIsNone(self.new.captain)

    def test_swap_inside_team_keeps_captain(self):
        BoardSlot.objects.filter(team=self.old, player=self.p1).delete()
        board._place(self.p1, self.new, "exp")
        self.new.captain = self.p2
        self.new.save()
        board.move(self.admin, self.p1.pk, self.new.pk, "mid")  # p2 swaps to exp inside the same team
        self.new.refresh_from_db()
        self.assertEqual(self.new.captain, self.p2)


@override_settings(LEAGUE_API_TOKEN=TOKEN)
class BoardPayloadTests(TestCase):
    def call(self, name, body, method="post", **kw):
        return getattr(self.client, method)(reverse(name, **kw), json.dumps(body), content_type="application/json", **AUTH)

    def test_bad_payloads_are_400(self):
        cases = [
            ("league_api_players", ["just a string"], "put"),
            ("league_api_players", [{"discord_id": "12345678", "nick": "x", "lanes": 5}], "put"),
            ("league_api_players", [{"discord_id": "12345678", "nick": "x", "lanes": "mid"}], "put"),
            ("league_api_roster_import", ["rize"], "post"),
            ("league_api_roster_import", [None], "post"),
            ("league_api_roster_import", [{"key": "a", "slots": ["jungle"]}], "post"),
            ("league_api_roster_import", [{"key": "a", "slots": {}, "subs": {"x": 1}}], "post"),
        ]
        for name, body, method in cases:
            r = self.call(name, body, method)
            self.assertEqual(r.status_code, 400, (name, body, r.content))
            self.assertFalse(r.json()["ok"])

    def test_set_roster_bad_payloads(self):
        BoardTeam.objects.create(key="rize", name="Rize")
        for body in ({"slots": ["x"]}, {"slots": {}, "subs": 5}, {"slots": {"mid": "12345678"}, "subs": "abc"}):
            r = self.call("league_api_team_roster", body, "put", kwargs={"key": "rize"})
            self.assertEqual(r.status_code, 400, (body, r.content))
        self.assertEqual(self.call("league_api_team_roster", [], "put", kwargs={"key": "rize"}).status_code, 400)

    def test_non_string_lane_entries_ignored(self):
        r = self.call("league_api_players", [{"discord_id": "12345678", "nick": "x", "lanes": [1, ["mid"], "mid"]}], "put")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(BoardPlayer.objects.get(discord_id="12345678").lanes, ["mid"])


class ClaimA4Tests(TestCase):
    def setUp(self):
        self.league, self.teams = make_league(2)
        self.t1, self.t2 = self.teams
        self.user = User.objects.create(username="u")
        self.client.force_login(self.user)

    def url(self, team):
        return f"/league/claim/{team.claim_token}/"

    def test_already_captain_of_this_team(self):
        set_captain(self.t1, self.user)
        r = self.client.get(self.url(self.t1))
        self.assertContains(r, "Вы уже капитан команды")
        self.assertContains(r, "Перейти в кабинет")
        self.assertNotContains(r, "Подтвердить")

    def test_captain_of_other_team_single_reason(self):
        set_captain(self.t1, self.user)
        set_captain(self.t2, None)
        r = self.client.get(self.url(self.t2))
        self.assertContains(r, "Вы уже капитан команды «Team0»")
        self.assertNotContains(r, "Подтвердить")
        r = self.client.post(self.url(self.t2))
        self.assertContains(r, "Вы уже капитан команды «Team0»")
        self.assertNotContains(r, "уже есть другой капитан")
        self.assertEqual(len(list(r.context["messages"])), 0)

    def test_taken_by_other_and_discord_mismatch(self):
        self.assertContains(self.client.get(self.url(self.t2)), "уже есть другой капитан")
        set_captain(self.t2, None)
        self.t2.captain_discord_id = "999"
        self.t2.save()
        DiscordIdentity.objects.create(user=self.user, discord_id=111)
        self.assertContains(self.client.get(self.url(self.t2)), "другим Discord-аккаунтом")

    def test_inactive_season_warns_on_get(self):
        set_captain(self.t2, None)
        self.league.season.is_active = False
        self.league.season.save()
        r = self.client.get(self.url(self.t2))
        self.assertContains(r, "не активен")
        self.assertNotContains(r, "Подтвердить")
        self.client.post(self.url(self.t2))
        self.t2.refresh_from_db()
        self.assertIsNone(self.t2.captain)


class RenderTests(TestCase):
    def page(self, tier):
        make_league(3, tier=tier)
        return self.client.get(f"/league/?tier={tier}").content.decode()

    def test_s_league_texts(self):
        s = self.page("S")
        self.assertNotIn("стыковой матч за место в лиге A", s)
        self.assertNotIn("оч..", s)
        self.assertIn("нет", s.split("Ходы после сезона")[1][:300])

    def test_a_and_b_league_texts(self):
        a = self.page("A")
        self.assertIn("кандидаты в лигу S", a)
        self.assertIn("стыковой матч с лигой B", a)
        self.assertNotIn("оч..", a)


class DisputeWindowTests(TestCase):
    def test_dispute_form_hidden_after_window(self):
        league, teams = make_league(2)
        m = LeagueMatch.objects.create(league=league, tour=1, home=teams[0], away=teams[1])
        LeagueMatch.objects.filter(pk=m.pk).update(
            status="reported", reported_by=teams[0], score_home=2, score_away=0,
            reported_at=timezone.now() - services.DISPUTE_WINDOW - timedelta(minutes=5))
        self.client.force_login(teams[1].captain)
        r = self.client.get("/league/my/")
        self.assertContains(r, "Время на спор вышло, результат подтвердит судья")
        self.assertNotContains(r, "/dispute/")
        LeagueMatch.objects.filter(pk=m.pk).update(reported_at=timezone.now() - timedelta(minutes=5))
        self.assertContains(self.client.get("/league/my/"), "/dispute/")


class JudgeLobbyTests(TestCase):
    def setUp(self):
        self.league, self.teams = make_league(2)
        self.judge = User.objects.create(username="judge", is_staff=True)
        self.m = LeagueMatch.objects.create(league=self.league, tour=1, home=self.teams[0], away=self.teams[1])
        self.client.force_login(self.judge)

    def action(self, **data):
        return self.client.post(reverse("league_match_action", args=[self.m.pk, "lobby"]), data)

    def test_judge_creates_lobby_and_returns_to_console(self):
        with mock.patch("arena.mlbb_lobby.create", return_value="a" * 24) as create, \
                mock.patch("arena.mlbb_lobby.current", return_value=OPEN), mock.patch("league.notify.to_users"):
            r = self.action(next="/console/league/?x=1")
            self.assertRedirects(r, "/console/league/?x=1", fetch_redirect_response=False)
            self.assertEqual(self.action().url, "/console/league/")
            self.assertEqual(self.action(next="//evil.example").url, "/console/league/")
        self.assertEqual(create.call_count, 1)
        self.assertEqual(LeagueMatch.objects.get(pk=self.m.pk).mlbb_lobby_id, "a" * 24)

    def test_judge_other_actions_still_need_captain(self):
        r = self.client.post(reverse("league_match_action", args=[self.m.pk, "ready"]))
        self.assertEqual(r.status_code, 403)

    def test_judge_lobby_open_error_goes_to_console(self):
        r = self.client.get(reverse("league_lobby_open", args=[self.m.pk]))  # no lobby yet
        self.assertRedirects(r, "/console/league/", fetch_redirect_response=False)
        with mock.patch("arena.mlbb_lobby.create", return_value="a" * 24), mock.patch("arena.mlbb_lobby.current", return_value=OPEN), \
                mock.patch("league.notify.to_users"):
            services.create_lobby(self.m, self.judge)
            r = self.client.get(reverse("league_lobby_open", args=[self.m.pk]))
        self.assertEqual(r.url, OPEN["url"])

    def test_repeated_create_makes_one_lobby(self):
        with mock.patch("arena.mlbb_lobby.create", return_value="a" * 24) as create, \
                mock.patch("arena.mlbb_lobby.current", return_value=OPEN), mock.patch("league.notify.to_users"):
            self.assertTrue(services.create_lobby(self.m, self.judge))
            self.assertFalse(services.create_lobby(self.m, self.judge))
        self.assertEqual(create.call_count, 1)

    def test_stale_request_does_not_create_second_lobby(self):
        # the request read the match (no lobby) before another click stored one; the lock re-read must notice it
        real = LeagueMatch.objects.select_related("home", "away", "league__season").get(pk=self.m.pk)
        LeagueMatch.objects.filter(pk=self.m.pk).update(mlbb_lobby_id="b" * 24)
        with mock.patch("arena.mlbb_lobby.create", return_value="c" * 24) as create, \
                mock.patch("league.services.LeagueMatch.objects.select_related") as sr:
            sr.return_value.get.return_value = real
            self.assertFalse(services.create_lobby(self.m, self.judge))
        create.assert_not_called()
        self.assertEqual(LeagueMatch.objects.get(pk=self.m.pk).mlbb_lobby_id, "b" * 24)


@override_settings(LEAGUE_API_TOKEN=TOKEN, DISCORD_JUDGE_IDS=frozenset({"888"}))
class JudgeApiActorTests(TestCase):
    def setUp(self):
        self.league, self.teams = make_league(2)
        self.m = LeagueMatch.objects.create(league=self.league, tour=1, home=self.teams[0], away=self.teams[1],
                                            scheduled_at=timezone.now())

    def post(self, actor, **data):
        body = {"match_id": self.m.pk, "action": "double_forfeit", "actor_discord_id": actor, **data}
        return self.client.post(reverse("league_api_judge"), json.dumps(body), content_type="application/json", **AUTH)

    def test_unlinked_or_missing_actor_forbidden(self):
        for actor in ("", "555", "abc", "9" * 30, "-1"):
            self.assertEqual(self.post(actor).status_code, 403, actor)
        self.assertFalse(MatchEvent.objects.filter(action="double_forfeit").exists())

    def test_listed_judge_id_with_linked_user_acts_and_is_logged(self):
        user = User.objects.create(username="listed")
        DiscordIdentity.objects.create(user=user, discord_id=888)
        r = self.post("888")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(MatchEvent.objects.filter(match=self.m, action="double_forfeit", actor=user).exists())

    def test_listed_id_without_linked_user_forbidden(self):
        self.assertEqual(self.post("888").status_code, 403)

    def test_linked_but_not_judge_forbidden(self):
        user = User.objects.create(username="plain")
        DiscordIdentity.objects.create(user=user, discord_id=777)
        self.assertEqual(self.post("777").status_code, 403)
        user.groups.add(manager_group())
        self.assertEqual(self.post("777").status_code, 200)


@override_settings(DEMO_MODE=True, PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class TournamentLobbyA4Tests(TestCase):
    def setUp(self):
        from arena.bracket import generate_bracket
        from arena.tests import test_brackets as bracket_fixture
        self.staff = User.objects.create_user('a4-judge', is_staff=True)
        tournament, _ = bracket_fixture.IncompleteBracketTests.tournament_with_teams(self, 4)
        generate_bracket(tournament, self.staff)
        self.match = tournament.matches.get(key='W1-1')
        self.client.force_login(self.match.team_a.captain)
        self.url = reverse('match_lobby_create', args=[self.match.pk])

    def test_next_console_redirect_and_unsafe_next_ignored(self):
        with mock.patch("arena.mlbb_lobby.create", return_value="a" * 24), mock.patch("arena.mlbb_lobby.current", return_value=OPEN):
            self.assertEqual(self.client.post(self.url, {"next": "/console/league/"}).url, "/console/league/")
            for bad in ("https://evil.example/console/", "//evil.example", "/league/my/", "/console/\\evil", ""):
                self.assertTrue(self.client.post(self.url, {"next": bad}).url.endswith("#lobby"), bad)

    def test_next_used_on_error_too(self):
        from django.core.exceptions import ValidationError
        with mock.patch("arena.mlbb_lobby.create", side_effect=ValidationError("down")):
            self.assertEqual(self.client.post(self.url, {"next": "/console/x/"}).url, "/console/x/")

    def test_repeated_create_one_lobby(self):
        with mock.patch("arena.mlbb_lobby.create", return_value="a" * 24) as create, mock.patch("arena.mlbb_lobby.current", return_value=OPEN):
            self.client.post(self.url)
            self.client.post(self.url)
        self.assertEqual(create.call_count, 1)

    def test_stale_match_object_does_not_create_second(self):
        from arena import mlbb_lobby
        from arena.models import Match
        stale = Match.objects.select_related("team_a", "team_b").get(pk=self.match.pk)
        Match.objects.filter(pk=self.match.pk).update(mlbb_lobby_id="b" * 24)
        with mock.patch("arena.mlbb_lobby.create", return_value="c" * 24) as create:
            self.assertFalse(mlbb_lobby.create_for_match(stale, self.staff))
        create.assert_not_called()
