import json

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase, override_settings
from django.urls import reverse

from arena.models import DiscordIdentity
from arena.roles import manager_group
from league import board
from league.models import BoardLog, BoardPlayer, BoardSlot, BoardTeam

User = get_user_model()
TOKEN = "t" * 40
AUTH = {"HTTP_AUTHORIZATION": f"Bearer {TOKEN}"}
ROSTER = [{"key": "rize", "name": "Rize", "emoji": "😠", "captainId": "100001",
           "slots": {"jungle": "100001", "roam": "100002", "mid": None, "exp": None, "gold": None}, "subs": ["100003"]},
          {"key": "nova", "name": "Nova", "emoji": "", "captainId": "200001",
           "slots": {"jungle": "200001", "roam": None, "mid": None, "exp": None, "gold": None}, "subs": []}]
PLAYERS = [{"discord_id": "100001", "nick": "Cap", "rank": 200, "peak": 210, "lanes": ["jungle"], "free_agent": False},
           {"discord_id": "100002", "nick": "Roamer", "rank": 150, "lanes": ["roam"]},
           {"discord_id": "100003", "nick": "Sub", "rank": None, "lanes": []},
           {"discord_id": "200001", "nick": "NovaCap", "rank": 120, "lanes": ["mid"]},
           {"discord_id": "300001", "nick": "Free", "rank": 190, "lanes": ["mid", "gold"], "free_agent": True},
           {"discord_id": "300002", "nick": "Other", "rank": 90, "lanes": ["exp"]}]


def user_with_discord(name, discord_id, **extra):
    user = User.objects.create(username=name, **extra)
    DiscordIdentity.objects.create(user=user, discord_id=int(discord_id))
    return user


@override_settings(LEAGUE_API_TOKEN=TOKEN)
class BoardApiTests(TestCase):
    def test_players_import_and_roster(self):
        r = self.client.put(reverse("league_api_players"), json.dumps(PLAYERS), content_type="application/json", **AUTH)
        self.assertEqual(r.json(), {"ok": True, "created": 6, "updated": 0})
        r = self.client.post(reverse("league_api_roster_import"), json.dumps({"teams": ROSTER}), content_type="application/json", **AUTH)
        self.assertEqual(r.json()["created"], ["rize", "nova"])
        data = self.client.get(reverse("league_api_roster"), **AUTH).json()
        rize = next(t for t in data["teams"] if t["key"] == "rize")
        self.assertEqual(rize["captain_discord_id"], "100001")
        self.assertEqual(rize["slots"]["roam"], "100002")
        self.assertEqual(rize["subs"], ["100003"])
        same = self.client.get(reverse("league_api_roster"), {"since": data["updated_at"]}, **AUTH).json()
        self.assertFalse(same["changed"])
        # a second import does not overwrite the rosters held by the site
        BoardSlot.objects.filter(player__discord_id="100002").delete()
        self.client.post(reverse("league_api_roster_import"), json.dumps(ROSTER), content_type="application/json", **AUTH)
        self.assertFalse(BoardSlot.objects.filter(player__discord_id="100002").exists())
        # players are updated in place, never duplicated
        self.client.put(reverse("league_api_players"), json.dumps([{**PLAYERS[0], "nick": "Cap2"}]), content_type="application/json", **AUTH)
        self.assertEqual(BoardPlayer.objects.get(discord_id="100001").nick, "Cap2")
        self.assertEqual(BoardPlayer.objects.count(), 6)

    def test_api_needs_token_and_valid_body(self):
        self.assertEqual(self.client.get(reverse("league_api_roster")).status_code, 401)
        r = self.client.put(reverse("league_api_players"), json.dumps([{"nick": "x"}]), content_type="application/json", **AUTH)
        self.assertEqual(r.status_code, 400)

    def test_deleted_team_frees_players(self):
        board.sync_players(PLAYERS)
        board.import_teams(ROSTER)
        board.import_teams([{"key": "nova", "deleted": True}])
        self.assertFalse(BoardTeam.objects.filter(key="nova").exists())
        self.assertFalse(BoardSlot.objects.filter(player__discord_id="200001").exists())


class BoardRulesTests(TestCase):
    def setUp(self):
        board.sync_players(PLAYERS)
        board.import_teams(ROSTER)
        self.rize, self.nova = BoardTeam.objects.get(key="rize"), BoardTeam.objects.get(key="nova")
        self.p = {p.discord_id: p for p in BoardPlayer.objects.all()}
        self.org = User.objects.create(username="org", is_staff=True)
        self.captain = user_with_discord("cap", "100001")

    def slot(self, did):
        return BoardSlot.objects.filter(player=self.p[did]).first()

    def test_captain_moves_pool_player_into_own_team_only(self):
        board.move(self.captain, self.p["300001"].pk, self.rize.pk, "mid")
        self.assertEqual((self.slot("300001").team, self.slot("300001").role), (self.rize, "mid"))
        with self.assertRaises(PermissionDenied):
            board.move(self.captain, self.p["300002"].pk, self.nova.pk, "exp")
        with self.assertRaises(PermissionDenied):  # cannot take a player from another team
            board.move(self.captain, self.p["200001"].pk, self.rize.pk, "gold")
        with self.assertRaises(PermissionDenied):
            board.move(User.objects.create(username="nobody"), self.p["300002"].pk, self.rize.pk, "exp")

    def test_lane_swap_and_back_to_pool(self):
        board.move(self.org, self.p["300001"].pk, self.rize.pk, "mid")
        board.move(self.org, self.p["300002"].pk, self.rize.pk, "mid")  # from the pool: the old mid goes to the pool
        self.assertIsNone(self.slot("300001"))
        board.move(self.org, self.p["100003"].pk, self.rize.pk, "roam")  # from subs: the old roam takes the sub place
        self.assertEqual(self.slot("100002").role, "sub")
        self.assertEqual(self.slot("100003").role, "roam")
        board.move(self.org, self.p["100001"].pk, None, "")
        self.rize.refresh_from_db()
        self.assertIsNone(self.rize.captain)  # the captain left the team
        self.assertTrue(BoardLog.objects.exists())

    def test_sub_limit(self):
        for n in range(4):
            board.add_player(self.org, self.rize.pk, f"extra{n}")
        with self.assertRaises(ValidationError):
            board.move(self.org, self.p["300002"].pk, self.rize.pk, "sub")

    def test_captain_hands_over_and_adds_outside_player(self):
        added = board.add_player(self.captain, self.rize.pk, "Новичок", "")
        self.assertFalse(added.from_bot)
        self.assertEqual(self.slot("100001").team, self.rize)
        with self.assertRaises(ValidationError):  # a known player of another team cannot be added
            board.add_player(self.captain, self.rize.pk, "", "200001")
        with self.assertRaises(ValidationError):
            board.set_captain(self.captain, self.rize.pk, self.p["300001"].pk)  # not in the team
        board.set_captain(self.captain, self.rize.pk, self.p["100002"].pk)
        with self.assertRaises(PermissionDenied):  # no longer the captain
            board.move(self.captain, self.p["300002"].pk, self.rize.pk, "exp")
        judge = User.objects.create(username="judge")
        judge.groups.add(manager_group())
        board.move(judge, self.p["300002"].pk, self.nova.pk, "exp")

    def test_page_and_actions(self):
        r = self.client.get(reverse("league_board"))
        self.assertContains(r, "Доска составов")
        self.assertContains(r, "Free")
        self.assertNotContains(r, 'draggable="true"')
        self.assertEqual(self.client.post(reverse("league_board_action"), {"action": "move"}).status_code, 403)
        self.client.force_login(self.captain)
        r = self.client.post(reverse("league_board_action"), {"action": "move", "player": self.p["300001"].pk, "team": self.rize.pk, "role": "gold"})
        self.assertTrue(r.json()["ok"])
        self.assertIn("Free", r.json()["html"])
        r = self.client.post(reverse("league_board_action"), {"action": "move", "player": self.p["300002"].pk, "team": self.nova.pk, "role": "gold"})
        self.assertEqual(r.status_code, 403)
        r = self.client.post(reverse("league_board_action"), {"action": "move", "player": self.p["300002"].pk, "team": "", "role": ""})
        self.assertTrue(r.json()["ok"])  # a pool player stays in the pool
        self.assertContains(self.client.get(reverse("league_board"), {"partial": "1"}), 'draggable="true"')

    def test_player_changes_own_nick(self):
        url = reverse("league_board_action")
        self.assertEqual(self.client.post(url, {"action": "nick", "nick": "x"}).status_code, 403)
        self.client.force_login(self.captain)
        self.assertContains(self.client.get(reverse("league_board")), "Ваш ник на доске")
        r = self.client.post(url, {"action": "nick", "nick": "  Новый   ник "})
        self.assertTrue(r.json()["ok"])
        self.assertIn("Новый ник", r.json()["html"])
        player = BoardPlayer.objects.get(discord_id="100001")
        self.assertEqual(player.site_nick, "Новый ник")
        board.sync_players([{**PLAYERS[0], "nick": "FromDiscord"}])  # the bot sync keeps the site nick
        player.refresh_from_db()
        self.assertEqual((player.nick, player.shown_nick), ("FromDiscord", "Новый ник"))
        self.assertEqual(board.roster(self.rize.pk)[0]["players"][0]["nick"], "Новый ник")
        for bad in ("a", "x" * 33, "ab​cd"):
            self.assertEqual(self.client.post(url, {"action": "nick", "nick": bad}).status_code, 400)
        self.client.post(url, {"action": "nick", "nick": ""})  # back to the Discord nick
        player.refresh_from_db()
        self.assertEqual(player.shown_nick, "FromDiscord")
        self.client.force_login(User.objects.create(username="stranger"))
        self.assertEqual(self.client.post(url, {"action": "nick", "nick": "Hacker"}).status_code, 403)

    def test_rank_name(self):
        self.assertEqual(board.rank_name(100), "Эпик I · 0★")
        self.assertEqual(board.rank_name(186), "Мифическая Слава · 50★")
        self.assertEqual(board.rank_name(None), "")


@override_settings(LEAGUE_API_TOKEN=TOKEN)
class BoardDiscordRosterTests(TestCase):
    def setUp(self):
        board.sync_players(PLAYERS)
        board.import_teams(ROSTER)
        self.org = User.objects.create(username="org", is_staff=True)
        self.rize = BoardTeam.objects.get(key="rize")

    def put(self, key, body):
        return self.client.put(reverse("league_api_team_roster", args=[key]), json.dumps(body), content_type="application/json", **AUTH)

    def test_bot_sets_whole_roster_last_write_wins(self):
        site_only = board.add_player(self.org, self.rize.pk, "БезДискорда")
        r = self.put("rize", {"captain_discord_id": "100002", "slots": {"jungle": "200001", "roam": "100002", "mid": "999999"}, "subs": ["300001"]})
        self.assertEqual(r.status_code, 200)
        team = r.json()["team"]
        self.assertEqual(team["captain_discord_id"], "100002")
        self.assertEqual(team["slots"]["jungle"], "200001")  # taken from Nova
        self.assertEqual(team["slots"]["mid"], "999999")  # unknown player created
        self.assertEqual(team["subs"], ["300001"])
        self.assertIn({"role": "sub", "nick": "БезДискорда", "discord_id": None}, team["players"])  # kept
        self.assertFalse(BoardSlot.objects.filter(player__discord_id="100001").exists())  # not named: back to the pool
        nova = BoardTeam.objects.get(key="nova")
        self.assertIsNone(nova.captain)  # its captain left for Rize
        self.assertTrue(BoardLog.objects.filter(text__startswith="Discord: состав Rize").exists())
        self.assertTrue(BoardSlot.objects.filter(player=site_only, team=self.rize).exists())

    def test_player_known_only_by_id_is_not_shown_as_a_number(self):
        self.put("rize", {"captain_discord_id": "999999", "slots": {"mid": "999999"}})
        page = self.client.get(reverse("league_board")).content.decode()
        self.assertIn("Игрок …9999", page)
        self.assertIn("Капитан: Игрок …9999", page)
        self.assertNotIn(">999999<", page)
        board.sync_players([{"discord_id": "999999", "nick": "Real"}])  # the bot sends the profile later
        self.assertContains(self.client.get(reverse("league_board")), "Капитан: Real")

    def test_bad_requests(self):
        self.assertEqual(self.put("nope", {"slots": {}}).status_code, 404)
        self.assertEqual(self.put("rize", {"slots": {"top": "100001"}}).status_code, 400)
        self.assertEqual(self.put("rize", {"slots": {"jungle": "100001"}, "subs": ["100001"]}).status_code, 400)
        self.assertEqual(self.client.put(reverse("league_api_team_roster", args=["rize"]), "{}", content_type="application/json").status_code, 401)


class LeagueFollowsBoardTests(TestCase):
    """Команды лиги с board_key повторяют доску (а доска — Discord)."""

    def setUp(self):
        from league.models import League, Season
        self.season = Season.objects.create(name="S1", is_active=True)
        self.a = League.objects.create(season=self.season, tier="A")
        self.b = League.objects.create(season=self.season, tier="B")
        board.sync_players(PLAYERS)
        board.import_teams(ROSTER)

    def team(self, key):
        from league.models import LeagueTeam
        return LeagueTeam.objects.get(board_key=key)

    def test_new_discord_team_joins_league_b_with_roster_and_mythic_stars(self):
        rize = self.team("rize")
        self.assertEqual(rize.league, self.b)
        self.assertEqual((rize.name, rize.emoji, rize.captain_discord_id, rize.captain_name), ("Rize", "😠", "100001", "Cap"))
        players = list(rize.players.order_by("order").values_list("nickname", "role", "stars"))
        self.assertEqual(players, [("Cap", "jungle", 64), ("Roamer", "roam", 14), ("Sub", "sub", None)])

    def test_roster_and_name_changes_follow_and_existing_team_stays_in_its_league(self):
        from league.models import LeagueTeam
        LeagueTeam.objects.filter(board_key="rize").update(league=self.a)
        board.import_teams([{**ROSTER[0], "name": "Rize Т3"}])
        board.set_roster("rize", {"captain_discord_id": "100002", "slots": {"jungle": "300001", "roam": "100002"}, "subs": []})
        rize = self.team("rize")
        self.assertEqual((rize.league, rize.name, rize.captain_name), (self.a, "Rize Т3", "Roamer"))
        self.assertEqual(list(rize.players.values_list("nickname", flat=True)), ["Free", "Roamer"])

    def test_disbanded_team_leaves_league_or_is_archived_after_playing(self):
        from league.models import LeagueMatch
        rize, nova = self.team("rize"), self.team("nova")
        LeagueMatch.objects.create(league=self.b, tour=1, home=rize, away=nova)
        board.import_teams([{"key": "nova", "deleted": True}, {"key": "rize", "deleted": True}])
        rize.refresh_from_db()
        self.assertIsNotNone(rize.withdrawn_at)  # played: stays in the season archive
        nova.refresh_from_db()
        self.assertIsNotNone(nova.withdrawn_at)

    def test_unlinked_and_placeholder_teams_are_left_alone(self):
        from league.models import LeagueTeam
        LeagueTeam.objects.create(league=self.a, name="Команда 4")
        board.import_teams([{**ROSTER[0], "name": "Rize 2"}])
        self.assertTrue(LeagueTeam.objects.filter(name="Команда 4", board_key="").exists())
