# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
from datetime import date, time, timedelta
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase
from django.utils import timezone

from league import services
from league.models import League, LeagueMatch, LeaguePlayer, LeagueTeam, RescheduleRequest, Season

S = LeagueMatch.Status
User = get_user_model()
EVIDENCE = "https://cdn.example.com/result.png"


def prepare(match, user):
    """Readiness and a 5-player lineup for the side this user captains (what a captain does before reporting)."""
    match = LeagueMatch.objects.select_related("home", "away").get(pk=match.pk)
    for side in ("home", "away"):
        team = getattr(match, side)
        if team.captain_id == user.pk:
            ids = list(team.players.order_by("order").values_list("pk", flat=True)[:5])
            LeagueMatch.objects.filter(pk=match.pk).update(**{f"ready_{side}_at": timezone.now(), f"lineup_{side}": ids})


def report_as(match, user, outcome, evidence=EVIDENCE, **kw):
    prepare(match, user)
    return services.report(match, user, outcome, evidence, **kw)


def make_league(n=4, legs=2, tier="A"):
    season = Season.objects.create(name="Сезон 1")
    league = League.objects.create(season=season, tier=tier, legs=legs)
    teams = []
    for i in range(n):
        cap = User.objects.create(username=f"cap{tier}{i}")
        team = LeagueTeam.objects.create(league=league, name=f"Team{i}", captain=cap)
        for j, role in enumerate(["jungle", "roam", "mid", "exp", "gold", "sub"]):
            LeaguePlayer.objects.create(team=team, nickname=f"p{i}{j}", role=role, order=j)
        teams.append(team)
    return league, teams


class ScheduleTests(TestCase):
    def setUp(self):
        self.judge = User.objects.create(username="judge", is_staff=True)

    def test_round_robin_every_pair_once_per_leg(self):
        for n in (3, 4, 5, 6, 9):
            tours = services.round_robin(range(n), legs=1)
            pairs = [frozenset(p) for t in tours for p in t]
            self.assertEqual(len(pairs), n * (n - 1) // 2)
            self.assertEqual(len(set(pairs)), len(pairs))
            for t in tours:  # nobody plays twice in a tour
                flat = [x for p in t for x in p]
                self.assertEqual(len(flat), len(set(flat)))

    def test_second_leg_swaps_home(self):
        tours = services.round_robin(range(4), legs=2)
        self.assertEqual(len(tours), 6)
        self.assertEqual(tours[3], [(b, a) for a, b in tours[0]])

    def test_generate_with_dates(self):
        league, teams = make_league(4)
        n = services.generate_schedule(league, self.judge, first_day=date(2026, 11, 21), weekdays=[1, 5], at=time(20, 0))
        self.assertEqual(n, 12)
        firsts = sorted({timezone.localtime(m.scheduled_at, services.league_tz()).date() for m in league.matches.all()})
        self.assertEqual(firsts[:3], [date(2026, 11, 21), date(2026, 11, 24), date(2026, 11, 28)])

    def test_generate_needs_judge_and_no_results(self):
        league, teams = make_league(4)
        with self.assertRaises(PermissionDenied):
            services.generate_schedule(league, teams[0].captain)
        services.generate_schedule(league, self.judge)
        m = league.matches.first()
        services.judge_result(m, self.judge, 2, 0)
        with self.assertRaises(ValidationError):
            services.generate_schedule(league, self.judge)


class ResultTests(TestCase):
    def setUp(self):
        self.judge = User.objects.create(username="judge", is_staff=True)
        self.league, self.teams = make_league(4)
        services.generate_schedule(self.league, self.judge)
        self.m = self.league.matches.order_by("pk").first()
        self.home, self.away = self.m.home, self.m.away

    def row(self, team):
        return next(r for r in services.standings(self.league) if r.team.pk == team.pk)

    def test_winner_reports_opponent_accepts(self):
        report_as(self.m, self.away.captain, "win")
        self.m.refresh_from_db()
        self.assertEqual((self.m.status, self.m.score_home, self.m.score_away), (S.REPORTED, 0, 2))
        self.assertEqual(self.row(self.away).points, 0)  # not counted until final
        with self.assertRaises(ValidationError):
            services.accept_report(self.m, self.away.captain)  # not the reporter's own report
        services.accept_report(self.m, self.home.captain)
        self.m.refresh_from_db()
        self.assertEqual(self.m.status, S.CONFIRMED)
        self.assertEqual((self.row(self.away).points, self.row(self.away).wins), (2, 1))
        self.assertEqual((self.row(self.home).points, self.row(self.home).losses), (0, 1))

    def test_draw_gives_one_point_each(self):
        report_as(self.m, self.home.captain, "draw")
        services.auto_confirm(timezone.now() + timedelta(hours=2, seconds=1))
        self.assertEqual((self.row(self.home).points, self.row(self.home).draws), (1, 1))
        self.assertEqual(self.row(self.away).points, 1)

    def test_auto_confirm_only_after_window(self):
        report_as(self.m, self.home.captain, "win")
        self.assertEqual(services.auto_confirm(timezone.now() + timedelta(hours=1)), 0)
        self.assertEqual(services.auto_confirm(timezone.now() + timedelta(hours=2, minutes=1)), 1)

    def test_dispute_within_window_then_judge_decides(self):
        report_as(self.m, self.home.captain, "win")
        with self.assertRaises(ValidationError):
            services.dispute(self.m, self.away.captain, "нет", now=timezone.now() + timedelta(hours=3))
        services.dispute(self.m, self.away.captain, "мы выиграли вторую карту")
        self.assertEqual(services.auto_confirm(timezone.now() + timedelta(days=1)), 0)
        services.judge_result(self.m, self.judge, 1, 1, "по скринам")
        self.m.refresh_from_db()
        self.assertEqual((self.m.status, self.m.score_home), (S.CONFIRMED, 1))

    def test_only_captains_of_the_match(self):
        stranger = User.objects.create(username="x")
        other_cap = next(t for t in self.teams if t.pk not in (self.home.pk, self.away.pk)).captain
        for user in (stranger, other_cap):
            with self.assertRaises(PermissionDenied):
                report_as(self.m, user, "win")

    def test_cannot_report_before_start(self):
        self.m.scheduled_at = timezone.now() + timedelta(hours=1)
        self.m.save()
        with self.assertRaises(ValidationError):
            report_as(self.m, self.home.captain, "win")

    def test_forfeit_is_2_0(self):
        services.forfeit(self.m, self.judge, self.away.pk, "не пришли")
        self.assertEqual(self.row(self.away).points, 2)
        self.assertEqual((self.row(self.home).points, self.row(self.home).diff), (0, -2))

    def test_double_forfeit_0_2_both(self):
        services.double_forfeit(self.m, self.judge, "обе не пришли")
        for team in (self.home, self.away):
            r = self.row(team)
            self.assertEqual((r.points, r.diff, r.losses, r.played), (0, -2, 1, 1))

    def test_reopen_returns_to_schedule(self):
        services.forfeit(self.m, self.judge, self.away.pk, "не пришли")
        services.reopen(self.m, self.judge, "ошибка")
        self.m.refresh_from_db()
        self.assertEqual((self.m.status, self.m.score_home), (S.SCHEDULED, None))

    def test_head_to_head_breaks_tie(self):
        a, b = self.home, self.away
        services.judge_result(self.m, self.judge, *((0, 2) if self.m.home_id == a.pk else (2, 0)))  # b beats a 2:0
        # give a +2 elsewhere and b a 0:2 loss so points and diff tie
        others = [m for m in self.league.matches.order_by("pk") if m.pk != self.m.pk]
        ma = next(m for m in others if a.pk in (m.home_id, m.away_id) and b.pk not in (m.home_id, m.away_id))
        services.forfeit(ma, self.judge, a.pk, "x")
        mb = next(m for m in others if b.pk in (m.home_id, m.away_id) and a.pk not in (m.home_id, m.away_id) and m.pk != ma.pk
                  and not ({m.home_id, m.away_id} & {ma.home_id, ma.away_id} - {a.pk}))
        services.forfeit(mb, self.judge, mb.home_id if mb.away_id == b.pk else mb.away_id, "x")
        table = [r.team.pk for r in services.standings(self.league)]
        self.assertLess(table.index(b.pk), table.index(a.pk))

    def test_ready_and_lineup(self):
        services.set_ready(self.m, self.home.captain)
        self.m.refresh_from_db()
        self.assertIsNotNone(self.m.ready_home_at)
        ids = list(self.home.players.values_list("pk", flat=True))
        with self.assertRaises(ValidationError):
            services.set_lineup(self.m, self.home.captain, ids)  # 6 players
        services.set_lineup(self.m, self.home.captain, ids[:5])
        with self.assertRaises(ValidationError):
            services.set_lineup(self.m, self.home.captain, list(self.away.players.values_list("pk", flat=True))[:5])


class RescheduleTests(TestCase):
    def setUp(self):
        self.judge = User.objects.create(username="judge", is_staff=True)
        self.league, _ = make_league(4)
        services.generate_schedule(self.league, self.judge, first_day=timezone.localdate() + timedelta(days=2), weekdays=list(range(7)))
        self.m = self.league.matches.order_by("pk").first()

    def test_request_agree_approve(self):
        when = timezone.now() + timedelta(days=5)
        req = services.request_reschedule(self.m, self.m.home.captain, when, "болеем")
        with self.assertRaises(ValidationError):
            services.answer_reschedule(req, self.m.home.captain, True)  # requester cannot agree
        services.answer_reschedule(req, self.m.away.captain, True)
        req.refresh_from_db()
        self.assertEqual(req.status, RescheduleRequest.Status.AGREED)
        with self.assertRaises(PermissionDenied):
            services.decide_reschedule(req, self.m.away.captain, True)
        services.decide_reschedule(req, self.judge, True)
        self.m.refresh_from_db()
        self.assertEqual(self.m.scheduled_at, when)

    def test_one_open_request(self):
        services.request_reschedule(self.m, self.m.home.captain, timezone.now() + timedelta(days=5))
        with self.assertRaises(ValidationError):
            services.request_reschedule(self.m, self.m.away.captain, timezone.now() + timedelta(days=6))


class ReminderTests(TestCase):
    def setUp(self):
        self.judge = User.objects.create(username="judge", is_staff=True)
        self.league, _ = make_league(4)
        services.generate_schedule(self.league, self.judge)
        self.m = self.league.matches.order_by("pk").first()

    def keys(self):
        from arena.notification_models import Notification
        return set(Notification.objects.values_list("event_key", flat=True))

    def test_windows(self):
        start = timezone.now() + timedelta(hours=10)
        LeagueMatch.objects.filter(pk=self.m.pk).update(scheduled_at=start)
        from league import notify
        notify.reminders()
        self.assertTrue(any(":24h:" in k for k in self.keys()))
        notify.reminders(start - timedelta(hours=1))
        self.assertTrue(any(":2h:" in k for k in self.keys()))
        notify.reminders(start - timedelta(minutes=10))
        keys = self.keys()
        self.assertTrue(any(":15m:" in k for k in keys) and any(":judge30:" in k for k in keys))

    def test_discord_webhook_on_final(self):
        with self.settings(LEAGUE_DISCORD_WEBHOOK_URL="https://discord.example/hook", DEMO_MODE=False), \
                mock.patch("league.notify.urllib.request.urlopen") as op, self.captureOnCommitCallbacks(execute=True):
            services.judge_result(self.m, self.judge, 2, 0)
        self.assertTrue(op.called)


class AuditFixTests(TestCase):
    def setUp(self):
        self.judge = User.objects.create(username="judge2", is_staff=True)
        self.league, self.teams = make_league(4)
        services.generate_schedule(self.league, self.judge, first_day=timezone.localdate() + timedelta(days=2), weekdays=list(range(7)))
        self.m = self.league.matches.order_by("pk").first()

    def test_home_games_balanced_within_a_leg(self):
        for n in (4, 5, 6, 8):
            tours = services.round_robin(range(n), legs=1)
            homes = {}
            for t in tours:
                for h, _ in t:
                    homes[h] = homes.get(h, 0) + 1
            counts = [homes.get(i, 0) for i in range(n)]
            self.assertLessEqual(max(counts) - min(counts), 1, (n, counts))

    def test_full_tie_at_season_end_needs_deciding_map(self):
        league, teams = make_league(3, legs=1, tier="B")
        services.generate_schedule(league, self.judge)
        for m in league.matches.all():
            services.judge_result(m, self.judge, 1, 1)
        rows = services.standings(league)
        self.assertTrue(all(r.needs_decider for r in rows))

    def test_head_to_head_orders_two_level_teams(self):
        league, (a, b, c, d) = make_league(4, legs=1, tier="B")
        services.generate_schedule(league, self.judge)
        ms = {frozenset((m.home_id, m.away_id)): m for m in league.matches.all()}

        def res(x, y, sx, sy):
            m = ms[frozenset((x.pk, y.pk))]
            services.judge_result(m, self.judge, *((sx, sy) if m.home_id == x.pk else (sy, sx)))
        # a and b: 4 points, +2 each; b won the direct match
        res(b, a, 2, 0); res(a, c, 2, 0); res(a, d, 2, 0); res(b, c, 0, 2); res(b, d, 2, 0); res(c, d, 0, 2)
        names = [r.team.pk for r in services.standings(league)]
        self.assertLess(names.index(b.pk), names.index(a.pk))
        self.assertFalse(any(r.needs_decider for r in services.standings(league)))

    def test_approve_needs_agreement_and_open_match(self):
        when = timezone.now() + timedelta(days=5)
        req = services.request_reschedule(self.m, self.m.home.captain, when)
        with self.assertRaises(ValidationError):
            services.decide_reschedule(req, self.judge, True)  # opponent has not agreed
        services.answer_reschedule(req, self.m.away.captain, True)
        services.forfeit(self.m, self.judge, self.m.home_id, "не пришли")
        req.refresh_from_db()
        self.assertEqual(req.status, RescheduleRequest.Status.DECLINED)  # closed when the match finished
        with self.assertRaises(ValidationError):
            services.decide_reschedule(req, self.judge, True)

    def test_judge_time_closes_open_request(self):
        req = services.request_reschedule(self.m, self.m.home.captain, timezone.now() + timedelta(days=5))
        services.set_time(self.m, self.judge, timezone.now() + timedelta(days=3))
        req.refresh_from_db()
        self.assertEqual(req.status, RescheduleRequest.Status.DECLINED)

    def test_set_time_refused_after_report(self):
        LeagueMatch.objects.filter(pk=self.m.pk).update(scheduled_at=timezone.now())
        report_as(self.m, self.m.home.captain, "win")
        with self.assertRaises(ValidationError):
            services.set_time(self.m, self.judge, timezone.now() + timedelta(days=1))

    def test_reopen_clears_ready_and_lineup(self):
        services.set_ready(self.m, self.m.home.captain, now=self.m.scheduled_at)
        with self.assertRaises(ValidationError):
            services.reopen(self.m, self.judge, "x")  # nothing to reopen
        services.forfeit(self.m, self.judge, self.m.home_id, "x")
        services.reopen(self.m, self.judge, "ошибка")
        self.m.refresh_from_db()
        self.assertIsNone(self.m.ready_home_at)
        self.assertEqual(self.m.lineup_home, [])

    def test_repeated_judge_result_is_a_no_op(self):
        services.judge_result(self.m, self.judge, 2, 0)
        n = self.m.events.count()
        services.judge_result(self.m, self.judge, 2, 0)
        self.assertEqual(self.m.events.count(), n)

    def test_same_user_cannot_captain_both_sides(self):
        LeagueTeam.objects.filter(pk=self.m.away_id).update(captain=self.m.home.captain)
        LeagueMatch.objects.filter(pk=self.m.pk).update(scheduled_at=timezone.now())
        with self.assertRaises(PermissionDenied):
            report_as(self.m, self.m.home.captain, "win")

    def test_inactive_season_blocks_captains(self):
        Season.objects.update(is_active=False)
        with self.assertRaises(ValidationError):
            services.set_ready(self.m, self.m.home.captain)


class IdentityTests(TestCase):
    def setUp(self):
        self.league, self.teams = make_league(3)
        LeagueTeam.objects.filter(pk__in=[t.pk for t in self.teams]).update(captain=None)
        for i, t in enumerate(self.teams):
            t.refresh_from_db()

    def test_claim_link_works_once_and_one_team_per_league(self):
        from league import identity
        user = User.objects.create(username="tg")
        token = self.teams[0].claim_token
        identity.claim_captain(user, token)
        self.teams[0].refresh_from_db()
        self.assertNotEqual(self.teams[0].claim_token, token)
        with self.assertRaises(ValidationError):
            identity.claim_captain(User.objects.create(username="late"), token)
        with self.assertRaises(ValidationError):
            identity.claim_captain(user, self.teams[1].claim_token)

    def test_discord_captain_wins_over_link(self):
        from arena.models import DiscordIdentity
        from league import identity
        team = self.teams[0]
        team.captain_discord_id = "555"
        team.save()
        identity.claim_captain(User.objects.create(username="first"), LeagueTeam.objects.get(pk=team.pk).claim_token)
        real = User.objects.create(username="real")
        DiscordIdentity.objects.create(user=real, discord_id=555)
        identity.link_user(real)
        team.refresh_from_db()
        self.assertEqual(team.captain_id, real.pk)

    def test_changing_captain_discord_id_resets_captain(self):
        team = self.teams[0]
        team.captain = User.objects.create(username="old")
        team.captain_discord_id = "1"
        team.save()
        team.refresh_from_db()
        old_token = team.claim_token
        team.captain_discord_id = "2"
        team.save()
        team.refresh_from_db()
        self.assertIsNone(team.captain_id)
        self.assertNotEqual(team.claim_token, old_token)


class StaleDeliveryTests(TestCase):
    def test_old_notifications_are_not_sent(self):
        from arena.notification_models import Notification
        from arena.notifications import _available
        u = User.objects.create(username="n")
        old = Notification.objects.create(user=u, event_key="old", title="t", telegram_id=1)
        Notification.objects.filter(pk=old.pk).update(created_at=timezone.now() - timedelta(days=2))
        Notification.objects.create(user=u, event_key="new", title="t", telegram_id=1)
        self.assertEqual(list(_available(timezone.now()).values_list("event_key", flat=True)), ["new"])


class MatchDayTests(TestCase):
    """Readiness window, report requirements, overdue matches and automatic technical losses (20.11.2026)."""

    def setUp(self):
        self.league, self.teams = make_league(4, legs=1)
        self.judge = User.objects.create(username="judge", is_staff=True)
        services.generate_schedule(self.league, self.judge)
        self.m = self.league.matches.select_related("home", "away").first()
        self.start = timezone.now() - timedelta(minutes=5)
        LeagueMatch.objects.filter(pk=self.m.pk).update(scheduled_at=self.start)

    def fresh(self):
        return LeagueMatch.objects.select_related("league").get(pk=self.m.pk)

    def test_readiness_opens_4_hours_before(self):
        LeagueMatch.objects.filter(pk=self.m.pk).update(scheduled_at=timezone.now() + timedelta(hours=5))
        with self.assertRaises(ValidationError):
            services.set_ready(self.m, self.m.home.captain)
        services.set_ready(self.m, self.m.home.captain, now=timezone.now() + timedelta(hours=1, minutes=1))
        self.assertIsNotNone(self.fresh().ready_home_at)

    def test_report_needs_readiness_lineup_and_screenshot(self):
        cap = self.m.home.captain
        with self.assertRaises(ValidationError):
            services.report(self.m, cap, "win", EVIDENCE)  # no readiness, no lineup
        prepare(self.m, cap)
        for bad in ("", "not a link", "ftp://x/y.png"):
            with self.assertRaises(ValidationError):
                services.report(self.m, cap, "win", bad)
        services.report(self.m, cap, "win", EVIDENCE)
        self.assertEqual((self.fresh().status, self.fresh().evidence_url), (S.REPORTED, EVIDENCE))

    def _late(self, hours):
        LeagueMatch.objects.filter(pk=self.m.pk).update(scheduled_at=timezone.now() - timedelta(hours=hours))

    def test_no_forfeit_before_deadline(self):
        self._late(23)
        self.assertEqual(services.auto_forfeit(), 0)
        self.assertEqual(self.fresh().status, S.SCHEDULED)

    def test_forfeit_to_the_side_without_readiness(self):
        self._late(25)
        LeagueMatch.objects.filter(pk=self.m.pk).update(ready_away_at=timezone.now())
        self.assertEqual(services.auto_forfeit(), 1)
        m = self.fresh()
        self.assertEqual((m.status, m.score_home, m.score_away), (S.FORFEIT, 0, 2))
        self.assertEqual(m.events.first().action, "auto_forfeit")

    def test_double_forfeit_when_neither_ready(self):
        self._late(25)
        services.auto_forfeit()
        self.assertEqual(self.fresh().status, S.DOUBLE_FORFEIT)

    def test_both_ready_stays_for_the_judge(self):
        self._late(48)
        LeagueMatch.objects.filter(pk=self.m.pk).update(ready_home_at=timezone.now(), ready_away_at=timezone.now())
        self.assertEqual(services.auto_forfeit(), 0)
        self.assertEqual(self.fresh().status, S.SCHEDULED)

    def test_league_settings_change_the_deadline(self):
        League.objects.filter(pk=self.league.pk).update(overdue_hours=1, forfeit_hours=2)
        self._late(4)
        services.auto_forfeit()
        self.assertEqual(self.fresh().status, S.DOUBLE_FORFEIT)

    def test_declined_reschedule_judge_gives_technical_loss(self):
        LeagueMatch.objects.filter(pk=self.m.pk).update(scheduled_at=timezone.now() + timedelta(days=1))
        req = services.request_reschedule(self.m, self.m.home.captain, timezone.now() + timedelta(days=2))
        services.answer_reschedule(req, self.m.away.captain, agree=False)
        req.refresh_from_db()
        self.assertTrue(req.declined_by_opponent)
        with self.assertRaises(PermissionDenied):
            services.review_declined(req, self.m.home.captain, True)
        services.review_declined(req, self.judge, True)
        m = self.fresh()
        self.assertEqual((m.status, m.score_home, m.score_away), (S.FORFEIT, 0, 2))
        with self.assertRaises(ValidationError):
            services.review_declined(req, self.judge, True)

    def test_declined_reschedule_judge_keeps_the_match(self):
        LeagueMatch.objects.filter(pk=self.m.pk).update(scheduled_at=timezone.now() + timedelta(days=1))
        req = services.request_reschedule(self.m, self.m.away.captain, timezone.now() + timedelta(days=2))
        services.answer_reschedule(req, self.m.home.captain, agree=False)
        services.review_declined(req, self.judge, False)
        self.assertEqual(self.fresh().status, S.SCHEDULED)
        req.refresh_from_db()
        self.assertIsNotNone(req.judge_reviewed_at)


class LobbyTests(TestCase):
    def setUp(self):
        self.league, self.teams = make_league(4, legs=1)
        self.judge = User.objects.create(username="judge", is_staff=True)
        services.generate_schedule(self.league, self.judge)
        self.m = self.league.matches.select_related("home", "away").first()

    def test_captain_creates_and_reuses_lobby_opponent_notified(self):
        open_state = {"status": "create", "url": "https://s.mobilelegends.com/x", "open": True, "win_camp": 0, "blue_kills": 0, "red_kills": 0}
        with mock.patch("arena.mlbb_lobby.create", return_value="a" * 24) as create, \
                mock.patch("arena.mlbb_lobby.current", return_value=open_state), \
                mock.patch("league.notify.to_users") as to_users, self.captureOnCommitCallbacks(execute=True):
            self.assertTrue(services.create_lobby(self.m, self.m.home.captain))
            self.assertFalse(services.create_lobby(self.m, self.m.away.captain))  # unplayed lobby is reused
            self.assertEqual(services.lobby_link(self.m.__class__.objects.get(pk=self.m.pk), self.m.away.captain), open_state["url"])
        create.assert_called_once()
        self.assertEqual(LeagueMatch.objects.get(pk=self.m.pk).mlbb_lobby_id, "a" * 24)
        self.assertTrue(any("Лобби MLBB" in c.args[2] for c in to_users.call_args_list))
        outsider = next(t for t in self.teams if t.pk not in (self.m.home_id, self.m.away_id)).captain
        with self.assertRaises(PermissionDenied):
            services.create_lobby(self.m, outsider)

    def test_closed_lobby_link_refused(self):
        LeagueMatch.objects.filter(pk=self.m.pk).update(mlbb_lobby_id="b" * 24)
        played = {"status": "result", "url": "", "open": False, "win_camp": 1, "blue_kills": 9, "red_kills": 3}
        with mock.patch("arena.mlbb_lobby.current", return_value=played):
            with self.assertRaises(ValidationError):
                services.lobby_link(LeagueMatch.objects.get(pk=self.m.pk), self.judge)


class AtomicGuardTests(TestCase):
    """select_for_update outside a transaction is a no-op on SQLite but a 500 on PostgreSQL (21.11.2026)."""

    def test_every_service_using_lock_is_atomic(self):
        import inspect
        from league import roster, season, services as svc
        for module in (svc, roster, season):
            for name, fn in inspect.getmembers(module, inspect.isfunction):
                if fn.__module__ != module.__name__ or name == "_lock":
                    continue
                src = inspect.getsource(fn)
                if "_lock(" in src or "select_for_update" in src:
                    self.assertTrue(hasattr(fn, "__wrapped__") or "transaction.atomic" in src,
                                    f"{module.__name__}.{name} locks rows without transaction.atomic")
