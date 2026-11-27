# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from league import services
from league.models import LeagueMatch, RescheduleRequest
from league.tests.test_services import make_league

User = get_user_model()
S = LeagueMatch.Status


class ConsoleLeagueTests(TestCase):
    def setUp(self):
        self.league, self.teams = make_league(4, legs=1)
        self.staff = User.objects.create(username="judge", is_staff=True)
        self.root = User.objects.create(username="root", is_staff=True, is_superuser=True)
        self.url = reverse("console_league")
        self.client.force_login(self.staff)
        services.generate_schedule(self.league, self.staff)
        self.m = self.league.matches.first()

    def post(self, **data):
        data.setdefault("league_id", self.league.pk)
        return self.client.post(self.url, data, follow=True)

    def fresh(self):
        self.m.refresh_from_db()
        return self.m

    def test_match_manager_gets_only_the_league_tab(self):
        from django.contrib.auth.models import Group
        from arena.roles import MATCH_MANAGER_GROUP
        moderator = User.objects.create(username="moderator")
        moderator.groups.add(Group.objects.get_or_create(name=MATCH_MANAGER_GROUP)[0])
        self.client.force_login(moderator)
        r = self.client.get(self.url)
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "СУДЕЙСКАЯ")
        self.assertNotContains(r, reverse("console_overview"))
        self.assertNotContains(r, reverse("console_payments"))
        self.assertNotContains(r, "/league/claim/")
        self.assertRedirects(self.client.get(reverse("console")), self.url)
        for name in ("console_overview", "console_payments", "console_teams"):
            self.assertEqual(self.client.get(reverse(name)).status_code, 403)
        self.post(action="result", match_id=self.m.pk, score="2:0")
        self.assertEqual(self.fresh().status, S.CONFIRMED)

    def test_staff_opens_and_non_staff_cannot(self):
        self.assertEqual(self.client.get(self.url).status_code, 200)
        self.client.force_login(User.objects.create(username="plain"))
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.assertEqual(self.post(action="result", match_id=self.m.pk, score="2:0").status_code, 403)
        self.assertEqual(self.fresh().status, S.SCHEDULED)

    def test_result_and_reopen(self):
        self.post(action="result", match_id=self.m.pk, score="1:1", note="ok")
        self.assertEqual((self.fresh().status, self.m.score_home), (S.CONFIRMED, 1))
        self.post(action="reopen", match_id=self.m.pk, reason="ошибка")
        self.assertEqual(self.fresh().status, S.SCHEDULED)

    def test_score_select_saves_each_value(self):
        for score, expected in (("0:2", (0, 2)), ("1:1", (1, 1)), ("2:0", (2, 0))):
            self.post(action="result", match_id=self.m.pk, score=score)
            m = self.fresh()
            self.assertEqual((m.score_home, m.score_away), expected)
            if score != "2:0":
                self.post(action="reopen", match_id=self.m.pk, reason="повтор")

    def test_page_has_no_inline_handlers(self):
        self.assertNotContains(self.client.get(self.url), " onchange=")
        self.assertNotContains(self.client.get(self.url), " onclick=")

    def test_invalid_score_shows_error(self):
        r = self.post(action="result", match_id=self.m.pk, score="5:0")
        self.assertContains(r, "Счёт BO2")
        self.assertEqual(self.fresh().status, S.SCHEDULED)

    def test_forfeit_and_double(self):
        self.post(action="forfeit", match_id=self.m.pk, winner=self.m.away_id, reason="неявка")
        self.assertEqual((self.fresh().status, self.m.score_away), (S.FORFEIT, 2))
        self.post(action="reopen", match_id=self.m.pk, reason="x")
        self.post(action="double", match_id=self.m.pk, reason="обе")
        self.assertEqual(self.fresh().status, S.DOUBLE_FORFEIT)

    def test_set_time(self):
        self.post(action="time", match_id=self.m.pk, when="2030-05-01T20:30")
        self.assertEqual(timezone.localtime(self.fresh().scheduled_at, services.league_tz()).strftime("%H:%M"), "20:30")

    def test_reschedule_approve_and_decline(self):
        when = timezone.now() + timedelta(days=3)
        req = RescheduleRequest.objects.create(match=self.m, requested_by=self.m.home, proposed_at=when,
                                               status=RescheduleRequest.Status.AGREED)
        self.assertContains(self.client.get(self.url), "Перенос")
        self.post(action="reschedule", req_id=req.pk, decision="approve", when="2030-06-01T19:00")
        req.refresh_from_db()
        self.assertEqual(req.status, RescheduleRequest.Status.APPROVED)
        req2 = RescheduleRequest.objects.create(match=self.m, requested_by=self.m.home, proposed_at=when)
        self.post(action="reschedule", req_id=req2.pk, decision="decline")
        req2.refresh_from_db()
        self.assertEqual(req2.status, RescheduleRequest.Status.DECLINED)

    def test_schedule_form_and_refusal_with_results(self):
        self.post(action="schedule", first_day="2030-05-01", weekdays=[2, 4], at="20:00")
        self.assertTrue(self.league.matches.filter(scheduled_at__isnull=False).exists())
        m = self.league.matches.first()
        self.post(action="result", match_id=m.pk, score="2:0")
        r = self.post(action="schedule", first_day="2030-05-01", weekdays=[2], at="20:00")
        self.assertContains(r, "не пересоздаётся")

    def test_disputed_in_queue(self):
        LeagueMatch.objects.filter(pk=self.m.pk).update(status=S.DISPUTED, score_home=2, score_away=0, dispute_reason="спорный")
        self.assertContains(self.client.get(self.url), "спорный")

    def test_claim_link_only_for_superuser(self):
        token = str(self.teams[0].claim_token)
        self.assertNotContains(self.client.get(self.url), token)
        self.client.force_login(self.root)
        self.assertContains(self.client.get(self.url), token)

    def test_queue_shows_overdue_and_declined_reschedule(self):
        LeagueMatch.objects.filter(pk=self.m.pk).update(scheduled_at=timezone.now() - timedelta(hours=2))
        other = self.league.matches.exclude(pk=self.m.pk).select_related("home", "away").first()
        LeagueMatch.objects.filter(pk=other.pk).update(scheduled_at=timezone.now() + timedelta(days=1))
        req = services.request_reschedule(other, other.home.captain, timezone.now() + timedelta(days=2))
        services.answer_reschedule(req, other.away.captain, agree=False)
        r = self.client.get(self.url)
        self.assertContains(r, "Просрочен:")
        self.assertContains(r, "Автотехлуз")
        self.assertContains(r, "Отказ в переносе:")
        self.post(action="declined", req_id=req.pk, decision="forfeit")
        other.refresh_from_db()
        self.assertEqual((other.status, other.score_home, other.score_away), (S.FORFEIT, 0, 2))
        self.assertNotContains(self.client.get(self.url), "Отказ в переносе:")

    def test_roster_edit_add_remove_and_captain_change(self):
        from league.models import LeaguePlayer, LeagueTeam
        team = self.league.teams.order_by("pk").first()
        old_token = team.claim_token
        self.post(action="team", team_id=team.pk, captain_discord_id="123456789012345678", captain_name="Новый", emoji="🔥")
        team.refresh_from_db()
        self.assertEqual((team.captain_discord_id, team.captain_name, team.captain_id), ("123456789012345678", "Новый", None))
        self.assertNotEqual(team.claim_token, old_token)
        self.post(action="team", team_id=team.pk, captain_discord_id="abc", captain_name="x", emoji="")
        self.assertEqual(LeagueTeam.objects.get(pk=team.pk).captain_discord_id, "123456789012345678")  # bad ID refused
        self.post(action="player", team_id=team.pk, nickname="Новичок", role="mid", discord_id="", stars="150")
        newbie = LeaguePlayer.objects.get(team=team, nickname="Новичок")
        self.assertEqual(newbie.stars, 150)
        self.post(action="player", team_id=team.pk, player_id=newbie.pk, nickname="Новичок2", role="gold", discord_id="", stars="")
        newbie.refresh_from_db()
        self.assertEqual((newbie.nickname, newbie.role, newbie.stars), ("Новичок2", "gold", None))
        self.post(action="player_delete", player_id=newbie.pk)
        self.assertFalse(LeaguePlayer.objects.filter(pk=newbie.pk).exists())

    def test_player_in_open_lineup_cannot_be_removed(self):
        from league.models import LeaguePlayer
        side_team = self.m.home
        ids = list(side_team.players.order_by("order").values_list("pk", flat=True)[:5])
        LeagueMatch.objects.filter(pk=self.m.pk).update(lineup_home=ids)
        self.post(action="player_delete", player_id=ids[0])
        self.assertTrue(LeaguePlayer.objects.filter(pk=ids[0]).exists())

    def test_move_team_only_without_matches(self):
        from league.models import League, LeagueTeam
        b = League.objects.create(season=self.league.season, tier="B")
        team = self.league.teams.first()
        self.post(action="move", team_id=team.pk, tier="B")
        self.assertEqual(LeagueTeam.objects.get(pk=team.pk).league_id, self.league.pk)  # has matches: refused
        self.league.matches.all().delete()
        self.post(action="move", team_id=team.pk, tier="B")
        self.assertEqual(LeagueTeam.objects.get(pk=team.pk).league_id, b.pk)
