# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.utils import timezone

from league import services
from league.models import LeagueMatch, MatchEvent, RescheduleRequest
from league.tests.test_services import make_league

User = get_user_model()
S = LeagueMatch.Status


class W2LeagueTests(TestCase):
    def setUp(self):
        self.league, self.teams = make_league(4, legs=1)
        self.judge = User.objects.create(username="judge", is_staff=True)
        services.generate_schedule(self.league, self.judge)
        self.t0 = self.teams[0]
        from django.db.models import Q
        self.ms = list(LeagueMatch.objects.filter(Q(home=self.t0) | Q(away=self.t0)).order_by('tour'))
        self.first, self.second = self.ms[0], self.ms[1]

    def test_two_cards_with_actions(self):
        LeagueMatch.objects.filter(pk=self.second.pk).update(status=S.DISPUTED)
        self.client.force_login(self.t0.captain)
        r = self.client.get("/league/my/")
        for m in (self.first,):
            self.assertContains(r, f"/league/my/match/{m.pk}/lobby/")
            self.assertContains(r, f"/league/my/match/{m.pk}/lineup/")
            self.assertContains(r, f"/league/my/match/{m.pk}/reschedule/")
        self.assertEqual(r.context["second"]["m"].pk, self.first.pk)
        self.assertEqual(r.context["current"]["m"].pk, self.second.pk)
        self.assertContains(r, self.first.opponent(self.t0).name)

    def test_tz_caption_and_proposed_time(self):
        self.client.force_login(self.t0.captain)
        self.assertContains(self.client.get("/league/my/"), "Время по Алматы (UTC+5)")
        when = timezone.now() + timedelta(days=3)
        cur = self.client.get("/league/my/").context["current"]["m"]
        services.request_reschedule(cur, self.t0.captain, when)
        r = self.client.get("/league/my/")
        local = timezone.localtime(when, services.league_tz())
        self.assertContains(r, f"Наш запрос на перенос на {local:%d.%m %H:%M}")

    def test_judge_approves_without_opponent_captain(self):
        opp = self.first.opponent(self.t0)
        opp.captain = None
        opp.save()
        req = services.request_reschedule(self.first, self.t0.captain, timezone.now() + timedelta(days=3))
        services.decide_reschedule(req, self.judge, True)
        req.refresh_from_db()
        self.assertEqual(req.status, RescheduleRequest.Status.APPROVED)
        self.assertTrue(MatchEvent.objects.filter(match=self.first, note__contains="у соперника нет капитана").exists())

    def test_console_shows_approve_without_captain(self):
        opp = self.first.opponent(self.t0)
        opp.captain = None
        opp.save()
        services.request_reschedule(self.first, self.t0.captain, timezone.now() + timedelta(days=3))
        self.client.force_login(self.judge)
        self.assertContains(self.client.get("/console/league/"), "У соперника нет капитана")

    def test_still_refused_with_captain(self):
        req = services.request_reschedule(self.first, self.t0.captain, timezone.now() + timedelta(days=3))
        with self.assertRaises(ValidationError):
            services.decide_reschedule(req, self.judge, True)

    def test_old_claim_link(self):
        import uuid
        old = uuid.uuid4()
        self.client.force_login(self.t0.captain)
        r = self.client.get(f"/league/claim/{old}/")
        self.assertContains(r, "уже капитан команды " + self.t0.name, status_code=200)
        self.assertContains(r, "/league/my/")
        stranger = User.objects.create(username="stranger")
        self.client.force_login(stranger)
        r = self.client.get(f"/league/claim/{old}/")
        self.assertContains(r, "Ссылка недействительна", status_code=404)
