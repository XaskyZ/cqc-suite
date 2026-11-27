# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase
from django.urls import reverse

from league import season as season_svc
from league import services
from league.models import DecidingMap, League, LeagueMatch, LeagueTeam, Season
from league.tests.test_services import make_league

User = get_user_model()
S = LeagueMatch.Status


class SeasonLifecycleTests(TestCase):
    def setUp(self):
        self.league, self.teams = make_league(4, legs=1)
        self.season = self.league.season
        self.b = League.objects.create(season=self.season, tier="B")
        self.org = User.objects.create(username="org", is_staff=True)
        services.generate_schedule(self.league, self.org)

    def play_all(self, draw=False):
        for m in self.league.matches.all():
            if draw:
                services.judge_result(m, self.org, 1, 1)
            else:  # the team created first wins every match
                home_first = m.home_id < m.away_id
                services.judge_result(m, self.org, 2 if home_first else 0, 0 if home_first else 2)

    def test_cannot_close_with_unplayed_matches(self):
        self.assertFalse(season_svc.state(self.season)["can_close"])
        with self.assertRaises(ValidationError):
            season_svc.close_season(self.season, self.org)

    def test_close_fixes_table_and_champion_then_results_are_frozen(self):
        self.play_all()
        judge = User.objects.create(username="j")
        with self.assertRaises(PermissionDenied):
            season_svc.close_season(self.season, judge)
        season_svc.close_season(self.season, self.org)
        self.league.refresh_from_db()
        self.season.refresh_from_db()
        self.assertFalse(self.season.is_active)
        self.assertEqual(self.league.champion, self.teams[0])
        self.assertEqual(self.league.final_table[0]["team"], self.teams[0].name)
        with self.assertRaises(ValidationError):
            services.reopen(self.league.matches.first(), self.org, "x")

    def test_full_tie_needs_deciding_map_before_close(self):
        self.play_all(draw=True)
        ties = season_svc.state(self.season)["ties"]
        self.assertEqual(len(ties["A"]), 4)
        with self.assertRaises(ValidationError):
            season_svc.close_season(self.season, self.org)
        t = self.teams
        with self.assertRaises(ValidationError):
            season_svc.record_decider(self.league, self.org, t[0].pk, t[0].pk)
        # three deciders give a full order: 3 > 2 > 1 > 0
        season_svc.record_decider(self.league, self.org, t[3].pk, t[2].pk)
        season_svc.record_decider(self.league, self.org, t[3].pk, t[1].pk)
        season_svc.record_decider(self.league, self.org, t[3].pk, t[0].pk)
        season_svc.record_decider(self.league, self.org, t[2].pk, t[1].pk)
        season_svc.record_decider(self.league, self.org, t[2].pk, t[0].pk)
        season_svc.record_decider(self.league, self.org, t[1].pk, t[0].pk)
        rows = services.standings(self.league)
        self.assertEqual([r.team.pk for r in rows], [t[3].pk, t[2].pk, t[1].pk, t[0].pk])
        self.assertFalse(any(r.needs_decider for r in rows))
        season_svc.close_season(self.season, self.org)
        self.assertEqual(League.objects.get(pk=self.league.pk).champion_id, t[3].pk)
        self.assertEqual(DecidingMap.objects.count(), 6)

    def test_next_season_moves_teams_and_copies_rosters(self):
        self.play_all()
        season_svc.close_season(self.season, self.org)
        champion = self.teams[0]
        moves = {champion.pk: "S", self.teams[3].pk: "B", self.teams[2].pk: "out"}
        new = season_svc.start_season(self.season, self.org, "Сезон 2", moves)
        self.assertTrue(new.is_active)
        tiers = dict(LeagueTeam.objects.filter(league__season=new).values_list("name", "league__tier"))
        self.assertEqual(tiers, {champion.name: "S", self.teams[1].name: "A", self.teams[3].name: "B"})
        copy = LeagueTeam.objects.get(league__season=new, name=champion.name)
        self.assertEqual(copy.players.count(), champion.players.count())
        self.assertEqual(copy.captain_id, champion.captain_id)
        self.assertNotEqual(copy.claim_token, champion.claim_token)
        with self.assertRaises(ValidationError):
            season_svc.start_season(self.season, self.org, "Сезон 3", {})  # an active season exists

    def test_public_archive_and_console_flow(self):
        self.play_all()
        self.client.force_login(self.org)
        url = reverse("console_league")
        self.assertContains(self.client.get(url), "Завершить сезон")
        self.client.post(url, {"action": "close_season", "league_id": self.league.pk})
        self.assertIsNotNone(Season.objects.get(pk=self.season.pk).closed_at)
        r = self.client.get(reverse("league_home"), {"tier": "A"})
        self.assertContains(r, "завершён")
        self.assertContains(r, f"Чемпион Лига A")
        r = self.client.get(url)
        self.assertContains(r, "Открыть новый сезон")
        data = {"action": "start_season", "league_id": self.league.pk, "name": "Сезон 2", f"move_{self.teams[0].pk}": "S"}
        self.client.post(url, data)
        new = Season.objects.get(is_active=True)
        self.assertEqual(new.name, "Сезон 2")
        self.assertContains(self.client.get(reverse("league_home"), {"season": self.season.pk, "tier": "A"}), self.teams[0].name)
        self.assertContains(self.client.get(reverse("league_home")), "Архив сезонов")


class StreamTests(TestCase):
    def setUp(self):
        self.league, self.teams = make_league(2)
        self.season = self.league.season
        self.org = User.objects.create(username="org", is_staff=True)

    def test_organizer_sets_stream_and_banner_shows(self):
        judge = User.objects.create(username="j")
        with self.assertRaises(PermissionDenied):
            season_svc.set_stream(self.season, judge, "https://www.tiktok.com/@cqc/live")
        with self.assertRaises(ValidationError):
            season_svc.set_stream(self.season, self.org, "http://example.com")
        self.client.force_login(self.org)
        self.client.post(reverse("console_league"), {"action": "stream", "league_id": self.league.pk,
                                                     "stream_url": "https://www.tiktok.com/@cqc/live"})
        self.season.refresh_from_db()
        self.assertEqual(self.season.stream_platform, "TikTok")
        for url in (reverse("home"), reverse("league_home")):
            r = self.client.get(url)
            self.assertContains(r, "Смотреть стрим")
            self.assertContains(r, "https://www.tiktok.com/@cqc/live")
        season_svc.set_stream(self.season, self.org, "")
        self.assertNotContains(self.client.get(reverse("home")), "Смотреть стрим")


class WithdrawnTeamTests(TestCase):
    def test_withdrawn_team_is_archived_and_results_stay(self):
        league, teams = make_league(3)
        org = User.objects.create(username="org", is_staff=True)
        services.generate_schedule(league, org)
        played = league.matches.first()
        services.judge_result(played, org, 1, 1)
        from django.utils import timezone
        LeagueTeam.objects.filter(pk=teams[0].pk).update(withdrawn_at=timezone.now())
        r = self.client.get(reverse("league_home"), {"tier": league.tier})
        self.assertEqual([row.team.pk for row in r.context["rows"]].count(teams[0].pk), 0)
        self.assertEqual(len(r.context["rows"]), 2)
        self.assertNotContains(self.client.get(reverse("league_teams")), teams[0].name)
        self.assertEqual(LeagueMatch.objects.get(pk=played.pk).score_home, 1)
