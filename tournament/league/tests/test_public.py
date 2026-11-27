# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from league.models import League, LeagueMatch, LeaguePlayer, LeagueTeam, Season


class PublicLeagueTests(TestCase):
    def test_pages_without_season(self):
        for name in ("league_home", "league_teams", "home"):
            self.assertEqual(self.client.get(reverse(name)).status_code, 200)

    def setUp(self):
        self.season = Season.objects.create(name="Сезон 1")

    def _data(self):
        a = League.objects.create(season=self.season, tier="A")
        League.objects.create(season=self.season, tier="B")
        League.objects.create(season=self.season, tier="S")
        t1 = LeagueTeam.objects.create(league=a, name="Alpha", emoji="X", captain_name="Cap")
        t2 = LeagueTeam.objects.create(league=a, name="Beta")
        LeaguePlayer.objects.create(team=t1, nickname="Nick1", role="mid", discord_id="987654321012", stars=40)
        LeagueMatch.objects.create(league=a, tour=1, home=t1, away=t2, status="confirmed", score_home=2, score_away=0)
        return a

    def test_empty_leagues_ok(self):
        for tier in "SAB":
            self.assertEqual(self.client.get(reverse("league_home"), {"tier": tier}).status_code, 200)

    def test_table_points_per_map(self):
        self._data()
        r = self.client.get(reverse("league_home"), {"tier": "A"})
        self.assertContains(r, "Alpha")
        self.assertContains(r, '<td class="pts">2</td>', html=False)

    def test_s_empty_state(self):
        self._data()
        self.assertContains(self.client.get(reverse("league_home"), {"tier": "S"}), "Лига S пока пуста")

    def test_no_discord_ids(self):
        self._data()
        for url in (reverse("league_home"), reverse("league_teams")):
            self.assertNotContains(self.client.get(url), "987654321012")
        self.assertContains(self.client.get(reverse("league_teams")), "Nick1")

    def test_home_league_cta(self):
        self._data()
        r = self.client.get(reverse("home"))
        self.assertContains(r, "Таблица лиги")
        self.assertContains(r, reverse("league_home"))

    def test_team_logo_replaces_emoji(self):
        a = self._data()
        a.teams.filter(name="Alpha").update(logo="league/logos/rize.png")
        r = self.client.get(reverse("league_home"), {"tier": "A"})
        self.assertContains(r, 'class="team-logo" src="/static/league/logos/rize.png"', html=False)
        self.assertContains(self.client.get(reverse("league_teams")), "league/logos/rize.png")

    def test_home_with_scheduled_match(self):
        from datetime import timedelta
        from django.utils import timezone
        a = self._data()
        home, away = a.teams.order_by("name")
        LeagueMatch.objects.create(league=a, tour=2, home=away, away=home, scheduled_at=timezone.now() + timedelta(days=1))
        LeagueMatch.objects.create(league=a, tour=3, home=home, away=away)  # no time yet
        r = self.client.get(reverse("home"))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Beta")

    def test_home_query_budget_and_labels(self):
        self._data()
        with CaptureQueriesContext(connection) as ctx:
            r = self.client.get(reverse("league_home"), {"tier": "A"})
        self.assertLess(len(ctx), 15)
        self.assertContains(r, "Лига / Сезон 1")
        self.assertContains(r, "Лига A")
        self.assertNotContains(r, " onchange=")
