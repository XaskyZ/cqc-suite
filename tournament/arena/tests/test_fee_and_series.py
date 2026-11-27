# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
"""Configurable entry fee and per-round BO plan (8-team double elimination from the organizers' scheme)."""
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.utils import timezone

from arena import bracket
from arena.models import Match, Participant, Payment, Team, TelegramIdentity, Tournament

PLAN = "W1=1,W2=3,W3=3,L1=3,L2=3,L3=3,L4=5,F=5"


class FeeAndSeriesTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.org = User.objects.create(username="org", is_staff=True)
        starts = timezone.now() + timedelta(days=2)
        self.t = Tournament.objects.create(
            title="T", rules="r", timezone_name="UTC", starts_at=starts, end_registration=starts - timedelta(hours=5),
            event_date=starts.date(), max_teams=8, roster_size=1, reserve_limit=0, reserves_pay=False,
            bracket_format=Tournament.Format.DOUBLE, best_of=1, final_best_of=5, grand_final_reset=False,
            series_plan=PLAN, entry_fee_kzt=10, terms_confirmed=True)

    def _team(self, n, status=Team.Status.CONFIRMED, paid=True):
        User = get_user_model()
        user = User.objects.create(username=f"c{n}")
        TelegramIdentity.objects.create(user=user, telegram_id=70000 + n)
        team = Team.objects.create(tournament=self.t, captain=user, name=f"S{n}", contact="tg", status=status,
                                   roster_checked_at=timezone.now(), roster_checked_by=self.org)
        p = Participant.objects.create(team=team, account=user, nickname=f"P{n}", game_id=str(100 + n), server_id="1",
                                       registration_confirmed=True)
        if paid:
            Payment.objects.create(participant=p, amount=10, status=Payment.Status.CONFIRMED, bank_reference=f"K{n}")
        else:
            Payment.objects.create(participant=p, amount=10)
        return team

    def test_double_elimination_uses_round_plan(self):
        for n in range(8):
            self._team(n)
        bracket.generate_bracket(self.t, self.org)
        self.assertEqual(Match.objects.count(), 14)
        got = {m.key: m.best_of for m in Match.objects.all()}
        expected = {"W1-1": 1, "W1-2": 1, "W1-3": 1, "W1-4": 1, "W2-1": 3, "W2-2": 3, "W3-1": 3,
                    "L1-1": 3, "L1-2": 3, "L2-1": 3, "L2-2": 3, "L3-1": 3, "L4-1": 5, "F1": 5}
        self.assertEqual(got, expected)

    def test_flexible_plan_with_lower_final_key(self):
        self.t.best_of = 3
        self.t.series_plan = "W1=1,LF=5,F=5"
        self.t.save()
        for n in range(8):
            self._team(n)
        bracket.generate_bracket(self.t, self.org)
        got = {m.key: m.best_of for m in Match.objects.all()}
        self.assertEqual((got["W1-1"], got["W2-1"], got["W3-1"], got["L1-1"], got["L3-1"], got["L4-1"], got["F1"]), (1, 3, 3, 3, 3, 5, 5))

    def test_fee_change_updates_untouched_payments_only(self):
        team = self._team(1, status=Team.Status.DRAFT, paid=False)
        self.t.entry_fee_kzt = 5
        self.t.save()
        self.assertEqual(Payment.objects.get(participant__team=team).amount, 5)

    def test_fee_locked_after_money_moved(self):
        self._team(1)
        self.t.entry_fee_kzt = 5
        with self.assertRaises(ValidationError):
            self.t.save()

    def test_bad_plan_rejected(self):
        self.t.series_plan = "W1=2"
        with self.assertRaises(ValidationError):
            self.t.save()


class OwnerRoleControlsTests(TestCase):
    def test_owner_grants_and_revokes_roles(self):
        from django.urls import reverse
        User = get_user_model()
        owner = User.objects.create(username="owner", is_staff=True, is_superuser=True)
        target = User.objects.create(username="mgr")
        self.client.force_login(owner)
        url = reverse("console_users_action", args=[target.pk])
        __import__("store.access", fromlist=["x"]).operator_group().user_set.add(owner)
        self.client.post(url, {"op": "grant_store"})
        target.refresh_from_db()
        # audit A1.1: store access is only the group, it never makes the user a tournament organizer
        self.assertTrue(target.groups.filter(name="store_operator").exists())
        self.assertFalse(target.is_staff)
        self.client.post(url, {"op": "grant_super"})
        target.refresh_from_db()
        self.assertTrue(target.is_superuser)
        self.assertContains(self.client.get(reverse("console_users_detail", args=[target.pk])), "Снять полные права")
        self.client.post(url, {"op": "revoke_super"})
        self.client.post(url, {"op": "revoke_store"})
        target.refresh_from_db()
        self.assertFalse(target.is_superuser or target.groups.exists())
        # an owner cannot change themselves; staff cannot use the action at all
        self.client.post(reverse("console_users_action", args=[owner.pk]), {"op": "revoke_super"})
        owner.refresh_from_db()
        self.assertTrue(owner.is_superuser)
        self.client.force_login(User.objects.create(username="st", is_staff=True))
        self.assertEqual(self.client.post(url, {"op": "grant_super"}).status_code, 403)


class PlayerLaneTests(TestCase):
    def test_captain_sets_position_and_it_shows(self):
        from django.urls import reverse
        User = get_user_model()
        starts = timezone.now() + timedelta(days=2)
        t = Tournament.objects.create(title="T", rules="r", timezone_name="UTC", starts_at=starts,
                                      end_registration=starts - timedelta(hours=5), event_date=starts.date(), max_teams=8,
                                      roster_size=1, reserve_limit=0, reserves_pay=False, best_of=1, final_best_of=3,
                                      grand_final_reset=False, terms_confirmed=True)
        cap = User.objects.create(username="cap")
        TelegramIdentity.objects.create(user=cap, telegram_id=1)
        team = Team.objects.create(tournament=t, captain=cap, name="A", contact="tg")
        p = Participant.objects.create(team=team, account=cap, nickname="Yotta", game_id="1", server_id="1")
        Payment.objects.create(participant=p, amount=t.entry_fee_kzt)
        other = User.objects.create(username="other")
        url = reverse("team_set_lane", args=[team.pk, p.pk])
        self.client.force_login(other)
        self.client.post(url, {"lane": "gold"})
        p.refresh_from_db()
        self.assertEqual(p.lane, "")
        self.client.force_login(cap)
        self.client.post(url, {"lane": "bogus"})
        p.refresh_from_db()
        self.assertEqual(p.lane, "")
        self.client.post(url, {"lane": "jungle"})
        p.refresh_from_db()
        self.assertEqual(p.lane, "jungle")
        self.assertContains(self.client.get(reverse("captain")), "Jungler")
        self.assertContains(self.client.get(reverse("teams")), "Jungler")


class DesignMockupsTests(TestCase):
    def test_staff_only_and_relaxed_csp_only_there(self):
        from django.urls import reverse
        User = get_user_model()
        url = reverse("console_design_show", args=["energy"])
        self.assertEqual(self.client.get(url).status_code, 302)
        self.client.force_login(User.objects.create(username="plain"))
        self.assertEqual(self.client.get(url).status_code, 403)
        self.client.force_login(User.objects.create(username="st", is_staff=True))
        page = self.client.get(reverse("console_design"))
        self.assertContains(page, "Воксельная арена")
        self.assertNotIn("unsafe-inline", page["Content-Security-Policy"])
        for slug in ("hud", "energy", "aurora", "voxel"):
            r = self.client.get(reverse("console_design_show", args=[slug]))
            self.assertEqual(r.status_code, 200)
            self.assertIn("unsafe-inline", r["Content-Security-Policy"])
            self.assertIn("<canvas", r.content.decode())
        self.assertEqual(self.client.get(reverse("console_design_show", args=["nope"])).status_code, 404)
