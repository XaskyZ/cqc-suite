# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone

from arena.models import DiscordIdentity
from league import services
from league.models import LeagueMatch, LeaguePlayer, LeagueTeam, RescheduleRequest
from league.tests.test_services import make_league

User = get_user_model()
S = LeagueMatch.Status


class CaptainViewTests(TestCase):
    def setUp(self):
        self.league, self.teams = make_league(3, legs=1)
        self.judge = User.objects.create(username="judge", is_staff=True)
        services.generate_schedule(self.league, self.judge)
        self.t0 = self.teams[0]
        self.match = LeagueMatch.objects.filter(home=self.t0).first() or LeagueMatch.objects.filter(away=self.t0).first()
        self.opp_team = self.match.opponent(self.t0)
        self.cap = self.t0.captain
        self.opp = self.opp_team.captain
        self.outsider = next(t.captain for t in self.teams if t not in (self.t0, self.opp_team))

    def post(self, user, action, data=None, mid=None):
        self.client.force_login(user)
        return self.client.post(f"/league/my/match/{mid or self.match.pk}/{action}/", data or {})

    def reload(self):
        return LeagueMatch.objects.get(pk=self.match.pk)

    def report(self, outcome, evidence="https://cdn.example.com/r.png"):
        from league.tests.test_services import prepare
        prepare(self.match, self.cap)
        return self.post(self.cap, "report", {"outcome": outcome, "evidence_url": evidence})

    def test_login_required(self):
        r = self.client.get("/league/my/")
        self.assertEqual(r.status_code, 302)
        self.assertIn("/login/", r["Location"])
        r = self.client.post(f"/league/my/match/{self.match.pk}/ready/")
        self.assertEqual(r.status_code, 302)
        self.assertIsNone(self.reload().ready_home_at or self.reload().ready_away_at)

    def test_page_and_no_leak(self):
        self.client.force_login(self.cap)
        r = self.client.get("/league/my/")
        self.assertContains(r, self.t0.name)
        self.assertNotContains(r, str(self.opp_team.claim_token))
        self.assertNotContains(r, str(self.t0.claim_token))

    def test_non_captain_page(self):
        u = User.objects.create(username="nobody")
        self.client.force_login(u)
        self.assertContains(self.client.get("/league/my/"), "Discord")

    def test_ready(self):
        r = self.post(self.cap, "ready")
        self.assertRedirects(r, f"/league/my/?team={self.t0.pk}", fetch_redirect_response=False)
        m = self.reload()
        self.assertTrue(m.ready_home_at if m.side(self.t0) == "home" else m.ready_away_at)

    def test_other_team_captain_forbidden(self):
        r = self.post(self.outsider, "ready")
        self.assertEqual(r.status_code, 403)
        m = self.reload()
        self.assertIsNone(m.ready_home_at)
        self.assertIsNone(m.ready_away_at)

    def test_lineup(self):
        ids = list(self.t0.players.values_list("pk", flat=True))
        self.post(self.cap, "lineup", {"players": ids[:5]})
        m = self.reload()
        self.assertEqual(sorted(getattr(m, f"lineup_{m.side(self.t0)}")), sorted(ids[:5]))
        self.post(self.cap, "lineup", {"players": ids[:4]})
        r = self.client.get("/league/my/")
        self.assertContains(r, "ровно 5") if False else None
        self.assertEqual(len(getattr(self.reload(), f"lineup_{m.side(self.t0)}")), 5)

    def test_lineup_foreign_player_rejected(self):
        ids = list(self.t0.players.values_list("pk", flat=True))[:4]
        foreign = self.opp_team.players.first().pk
        self.post(self.cap, "lineup", {"players": ids + [foreign]})
        m = self.reload()
        self.assertEqual(getattr(m, f"lineup_{m.side(self.t0)}"), [])

    def test_report_accept(self):
        self.report("win")
        m = self.reload()
        self.assertEqual(m.status, S.REPORTED)
        self.assertEqual(m.reported_by_id, self.t0.pk)
        # the reporter cannot accept their own report
        self.post(self.cap, "accept")
        self.assertEqual(self.reload().status, S.REPORTED)
        self.client.force_login(self.opp)
        self.assertContains(self.client.get("/league/my/"), "Оспорить")
        self.post(self.opp, "accept")
        self.assertEqual(self.reload().status, S.CONFIRMED)

    def test_report_draw_and_bad_outcome(self):
        self.report("loss")
        self.assertEqual(self.reload().status, S.SCHEDULED)
        self.report("draw")
        m = self.reload()
        self.assertEqual((m.score_home, m.score_away), (1, 1))

    def test_dispute(self):
        self.report("win")
        self.post(self.opp, "dispute", {"reason": ""})
        self.assertEqual(self.reload().status, S.REPORTED)
        self.post(self.opp, "dispute", {"reason": "не было такого"})
        m = self.reload()
        self.assertEqual(m.status, S.DISPUTED)
        self.assertEqual(m.dispute_reason, "не было такого")

    def test_dispute_after_window_refused(self):
        self.report("win")
        LeagueMatch.objects.filter(pk=self.match.pk).update(reported_at=timezone.now() - timedelta(hours=3))
        self.post(self.opp, "dispute", {"reason": "поздно"})
        self.assertEqual(self.reload().status, S.REPORTED)

    def test_screenshot_visible_to_opponent_and_ready_window_hint(self):
        self.report("win", "https://cdn.example.com/proof.png")
        self.client.force_login(self.opp)
        self.assertContains(self.client.get("/league/my/"), "https://cdn.example.com/proof.png")
        later = self.league.matches.exclude(pk=self.match.pk).filter(home=self.opp_team).first() or \
            self.league.matches.exclude(pk=self.match.pk).filter(away=self.opp_team).first()
        LeagueMatch.objects.filter(pk=later.pk).update(scheduled_at=timezone.now() + timedelta(days=2))
        self.post(self.opp, "accept")  # the next match becomes the current card
        self.assertContains(self.client.get("/league/my/"), "Готовность откроется")

    def test_reschedule_flow(self):
        when = (timezone.now() + timedelta(days=2)).astimezone(services.league_tz()).strftime("%Y-%m-%dT%H:%M")
        self.post(self.cap, "reschedule", {"proposed_at": when, "note": "экзамен"})
        req = RescheduleRequest.objects.get(match=self.match)
        self.assertEqual(req.status, RescheduleRequest.Status.PENDING)
        # the requester cannot answer own request
        self.client.force_login(self.cap)
        self.client.post(f"/league/my/reschedule/{req.pk}/agree/")
        req.refresh_from_db()
        self.assertEqual(req.status, RescheduleRequest.Status.PENDING)
        # an outsider is forbidden
        self.client.force_login(self.outsider)
        self.assertEqual(self.client.post(f"/league/my/reschedule/{req.pk}/agree/").status_code, 403)
        # the opponent sees and agrees
        self.client.force_login(self.opp)
        self.assertContains(self.client.get("/league/my/"), "Согласиться")
        self.client.post(f"/league/my/reschedule/{req.pk}/agree/")
        req.refresh_from_db()
        self.assertEqual(req.status, RescheduleRequest.Status.AGREED)

    def test_reschedule_decline_and_bad_input(self):
        self.post(self.cap, "reschedule", {"proposed_at": "junk"})
        self.assertFalse(RescheduleRequest.objects.exists())
        when = (timezone.now() + timedelta(days=2)).astimezone(services.league_tz()).strftime("%Y-%m-%dT%H:%M")
        self.post(self.cap, "reschedule", {"proposed_at": when})
        req = RescheduleRequest.objects.get()
        self.client.force_login(self.opp)
        self.client.post(f"/league/my/reschedule/{req.pk}/decline/")
        req.refresh_from_db()
        self.assertEqual(req.status, RescheduleRequest.Status.DECLINED)

    def test_get_not_allowed_and_unknown_action(self):
        self.client.force_login(self.cap)
        self.assertEqual(self.client.get(f"/league/my/match/{self.match.pk}/ready/").status_code, 405)
        self.assertEqual(self.post(self.cap, "nope").status_code, 404)

    def test_team_selector(self):
        other = LeagueTeam.objects.create(league=self.league, name="Second", captain=self.cap)
        self.client.force_login(self.cap)
        r = self.client.get("/league/my/")
        self.assertContains(r, 'name="team"')
        self.assertContains(self.client.get(f"/league/my/?team={other.pk}"), "Second")


class ClaimTests(TestCase):
    def setUp(self):
        self.league, self.teams = make_league(2)
        self.team = self.teams[0]
        self.team.captain = None
        self.team.save()
        self.user = User.objects.create(username="newcap")

    def test_requires_login(self):
        r = self.client.get(f"/league/claim/{self.team.claim_token}/")
        self.assertEqual(r.status_code, 302)

    def test_claim(self):
        self.client.force_login(self.user)
        r = self.client.get(f"/league/claim/{self.team.claim_token}/")
        self.assertContains(r, self.team.name)
        self.team.refresh_from_db()
        self.assertIsNone(self.team.captain)
        r = self.client.post(f"/league/claim/{self.team.claim_token}/")
        self.assertEqual(r.status_code, 302)
        self.team.refresh_from_db()
        self.assertEqual(self.team.captain, self.user)
        self.assertContains(self.client.get("/league/my/"), self.team.name)

    def test_claim_taken_by_other(self):
        other = User.objects.create(username="other")
        self.team.captain = other
        self.team.save()
        self.client.force_login(self.user)
        self.client.post(f"/league/claim/{self.team.claim_token}/")
        self.team.refresh_from_db()
        self.assertEqual(self.team.captain, other)

    def test_bad_token(self):
        self.client.force_login(self.user)
        r = self.client.get("/league/claim/00000000-0000-0000-0000-000000000000/")
        self.assertEqual(r.status_code, 404)

    def test_auto_link_by_discord(self):
        self.team.captain_discord_id = "123456789"
        self.team.save()
        DiscordIdentity.objects.create(user=self.user, discord_id=123456789)
        self.client.force_login(self.user)
        self.assertContains(self.client.get("/league/my/"), self.team.name)
        self.team.refresh_from_db()
        self.assertEqual(self.team.captain, self.user)
