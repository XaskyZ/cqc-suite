# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
from datetime import timedelta

from django.contrib.admin.models import LogEntry
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from arena import services
from arena.bracket import generate_bracket
from arena.models import Participant, Payment, PaymentAudit, Team, TelegramIdentity, Tournament


class OutsideRegistrationTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.staff = User.objects.create(username="organizer", is_staff=True)
        self.plain = User.objects.create(username="plain")
        starts = timezone.now() - timedelta(hours=1)  # registration is over and the start time has passed
        self.t = Tournament.objects.create(
            registration_open=False, terms_confirmed=True, rules="r", starts_at=starts,
            end_registration=starts - timedelta(hours=1), event_date=starts.date(), timezone_name="UTC",
            max_teams=2, roster_size=1, reserve_limit=0, reserves_pay=False,
            best_of=1, final_best_of=1, grand_final_reset=False)
        self.ready = self.team("Ready", Team.Status.CONFIRMED)
        self.draft = self.team("Late", Team.Status.DRAFT)

    def team(self, name, status):
        user = get_user_model().objects.create(username=f"cap-{name}")
        TelegramIdentity.objects.create(user=user, telegram_id=50000 + user.pk)
        team = Team.objects.create(tournament=self.t, captain=user, name=name, contact="c", status=status,
                                   roster_checked_at=timezone.now() if status == Team.Status.CONFIRMED else None)
        player = Participant.objects.create(team=team, account=user, nickname=name, game_id=str(user.pk),
                                            server_id="1", registration_confirmed=True)
        if status == Team.Status.CONFIRMED:
            Payment.objects.create(participant=player, status=Payment.Status.CONFIRMED, bank_reference=f"B{user.pk}")
        else:
            Payment.objects.create(participant=player)
        return team

    def post(self, data):
        return self.client.post(reverse("console_matches"), data, follow=True)

    def test_builder_shows_button_and_limit_field(self):
        self.client.force_login(self.staff)
        page = self.client.get(reverse("console_matches"))
        self.assertContains(page, f'name="take" value="{self.draft.pk}"')
        self.assertContains(page, "Принять вне регистрации")
        self.assertContains(page, "Лимит команд")

    def test_take_ignores_deadline_and_confirms_fees(self):
        self.client.force_login(self.staff)
        page = self.post({"action": "build", "take": self.draft.pk})
        self.assertContains(page, "принята вне регистрации")
        self.draft.refresh_from_db()
        self.assertEqual(self.draft.status, Team.Status.CONFIRMED)
        self.assertIsNotNone(self.draft.submitted_at)
        payment = Payment.objects.get(participant__team=self.draft)
        self.assertEqual((payment.status, payment.reviewed_by), (Payment.Status.CONFIRMED, self.staff))
        self.assertTrue(PaymentAudit.objects.filter(payment=payment, to_status=Payment.Status.CONFIRMED, actor_user=self.staff).exists())
        self.assertTrue(LogEntry.objects.filter(object_id=str(self.draft.pk), user=self.staff,
                                                change_message__contains="вне регистрации").exists())

    def test_incomplete_roster_is_refused(self):
        Tournament.objects.filter(pk=self.t.pk).update(roster_size=2)
        with self.assertRaisesMessage(ValidationError, "1 из 2"):
            services.admit_outside_registration(self.draft, self.staff)
        self.draft.refresh_from_db()
        self.assertEqual(self.draft.status, Team.Status.DRAFT)
        self.assertFalse(LogEntry.objects.filter(object_id=str(self.draft.pk)).exists())

    def test_only_draft_teams(self):
        with self.assertRaisesMessage(ValidationError, "Сбор состава"):
            services.admit_outside_registration(self.ready, self.staff)

    def test_staff_only(self):
        with self.assertRaises(PermissionDenied):
            services.admit_outside_registration(self.draft, self.plain)
        with self.assertRaises(PermissionDenied):
            services.set_team_limit(self.t, self.plain, 4)
        self.client.force_login(self.plain)
        self.assertEqual(self.client.post(reverse("console_matches"), {"action": "build", "take": self.draft.pk}).status_code, 403)
        self.assertEqual(self.client.post(reverse("console_matches"), {"action": "limit", "max_teams": 4}).status_code, 403)
        self.draft.refresh_from_db()
        self.t.refresh_from_db()
        self.assertEqual((self.draft.status, self.t.max_teams), (Team.Status.DRAFT, 2))

    def test_refused_after_bracket(self):
        self.team("Other", Team.Status.CONFIRMED)
        generate_bracket(self.t, self.staff)
        with self.assertRaisesMessage(ValidationError, "Сетка уже сформирована"):
            services.admit_outside_registration(self.draft, self.staff)
        with self.assertRaisesMessage(ValidationError, "после формирования сетки"):
            services.set_team_limit(self.t, self.staff, 4)

    def test_full_tournament_needs_higher_limit(self):
        self.team("Other", Team.Status.CONFIRMED)
        with self.assertRaisesMessage(ValidationError, "Поднимите лимит"):
            services.admit_outside_registration(self.draft, self.staff)
        self.client.force_login(self.staff)
        self.assertContains(self.post({"action": "limit", "max_teams": "4"}), "Лимит команд сохранён")
        self.t.refresh_from_db()
        self.assertEqual(self.t.max_teams, 4)
        entry = LogEntry.objects.get(change_message__startswith="Лимит команд")
        self.assertEqual((entry.user, entry.object_id, entry.change_message), (self.staff, str(self.t.pk), "Лимит команд: 2 -> 4"))
        services.admit_outside_registration(self.draft, self.staff)
        self.draft.refresh_from_db()
        self.assertEqual(self.draft.status, Team.Status.CONFIRMED)
        journal = self.client.get(reverse("console_journal"), {"type": "team"})
        self.assertContains(journal, "Лимит команд: 2 -&gt; 4")
        self.assertContains(journal, "вне регистрации")

    def test_limit_validation(self):
        with self.assertRaisesMessage(ValidationError, "2, 4, 8"):
            services.set_team_limit(self.t, self.staff, 6)
        Tournament.objects.filter(pk=self.t.pk).update(max_teams=4)
        self.team("Second", Team.Status.PENDING)
        self.team("Third", Team.Status.PENDING)
        with self.assertRaisesMessage(ValidationError, "меньше числа"):
            services.set_team_limit(self.t, self.staff, 2)
        with self.assertRaisesMessage(ValidationError, "число"):
            services.set_team_limit(self.t, self.staff, "x")
        self.t.refresh_from_db()
        self.assertEqual(self.t.max_teams, 4)
        self.assertFalse(LogEntry.objects.filter(change_message__startswith="Лимит команд").exists())


class BracketTreeTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.staff = User.objects.create(username="organizer", is_staff=True)
        starts = timezone.now() + timedelta(days=2)
        self.t = Tournament.objects.create(
            registration_open=True, terms_confirmed=True, rules="r", starts_at=starts,
            end_registration=starts - timedelta(hours=1), event_date=starts.date(), timezone_name="UTC",
            max_teams=16, roster_size=1, reserve_limit=0, reserves_pay=False,
            best_of=3, final_best_of=5, grand_final_reset=True)
        ids = []
        for n in range(9):
            user = User.objects.create(username=f"u{n}")
            team = Team.objects.create(tournament=self.t, captain=user, name=f"Team {n + 1}", contact="c",
                                       status=Team.Status.CONFIRMED, roster_checked_at=timezone.now())
            TelegramIdentity.objects.create(user=user, telegram_id=70000 + user.pk)
            player = Participant.objects.create(team=team, account=user, nickname=f"N{n}", game_id=str(user.pk),
                                                server_id="1", registration_confirmed=True)
            Payment.objects.create(participant=player, status=Payment.Status.CONFIRMED, bank_reference=f"T{n}")
            ids.append(team.pk)
        generate_bracket(self.t, self.staff, team_ids=ids, shuffle=False)

    def test_tree_is_drawn_publicly_and_in_console(self):
        from arena import bracket_tree
        from arena.models import Match
        tree = bracket_tree.build(list(Match.objects.filter(tournament=self.t)), lambda m: f"/m/{m.pk}/")
        keys = [b["match"].key for b in tree["boxes"]]
        self.assertEqual(len(keys), len(set(keys)))
        self.assertTrue(tree["paths"])
        boxes = {(b["x"], b["y"]) for b in tree["boxes"]}
        self.assertEqual(len(boxes), len(tree["boxes"]))  # no two boxes on the same spot
        self.assertTrue(all(b["match"].resolution not in ("bye", "empty") for b in tree["boxes"]))
        public = self.client.get(reverse("bracket"))
        self.assertContains(public, 'class="bt"')
        self.assertContains(public, "Верхняя сетка")
        self.assertContains(public, "Нижняя сетка")
        self.client.force_login(self.staff)
        self.assertContains(self.client.get(reverse("console_matches")), 'class="bt"')

    def test_svg_coordinates_are_whole_numbers_under_russian_locale(self):
        import re
        from django.utils import translation
        with translation.override("ru"):
            html = self.client.get(reverse("bracket")).content.decode()
        svg = html[html.index('<svg class="bt"'):html.index("</svg>")]
        self.assertFalse(re.findall(r'(?:x|y|width|height|viewBox)="[^"]*,', svg))

    def test_organizer_swaps_teams_and_bye_advancement_follows(self):
        from arena.models import Match
        team = {t.name: t for t in Team.objects.filter(tournament=self.t)}
        bye_team, first_round = team["Team 2"], team["Team 9"]  # seed 2 advanced by bye, seed 9 plays round 1
        self.assertTrue(Match.objects.filter(tournament=self.t, winner=bye_team, resolution="bye").exists())
        public = self.client.get(reverse("bracket"))
        self.assertNotContains(public, "data-bracket-edit")
        self.assertEqual(self.client.post(reverse("bracket_swap"), {"first": bye_team.pk, "second": first_round.pk}).status_code, 302)
        self.client.force_login(self.staff)
        self.assertContains(self.client.get(reverse("bracket")), "data-bracket-edit")
        self.client.post(reverse("bracket_swap"), {"first": bye_team.pk, "second": first_round.pk})
        self.assertTrue(Match.objects.filter(tournament=self.t, winner=first_round, resolution="bye").exists())
        self.assertFalse(Match.objects.filter(tournament=self.t, resolution="bye", winner=bye_team).exists())
        self.assertTrue(LogEntry.objects.filter(change_message__contains="Обмен местами").exists())

    def test_team_that_played_cannot_move(self):
        from arena.bracket import swap_teams
        from arena.models import Match
        match = Match.objects.filter(tournament=self.t, team_a__isnull=False, team_b__isnull=False, completed_at__isnull=True).first()
        Match.objects.filter(pk=match.pk).update(started_at=timezone.now())
        other = Team.objects.filter(tournament=self.t).exclude(pk__in=(match.team_a_id, match.team_b_id)).first()
        with self.assertRaises(ValidationError):
            swap_teams(self.t, match.team_a_id, other.pk, self.staff)
        with self.assertRaises(PermissionDenied):
            swap_teams(self.t, other.pk, match.team_b_id, get_user_model().objects.create(username="nobody"))

    def test_drag_and_drop_swap_answers_json_without_reload(self):
        team = {t.name: t for t in Team.objects.filter(tournament=self.t)}
        self.client.force_login(self.staff)
        page = self.client.get(reverse("bracket"))
        self.assertContains(page, 'id="bt-tree"')
        self.assertContains(page, "перетащите на другую команду")
        ok = self.client.post(reverse("bracket_swap"), {"first": team["Team 1"].pk, "second": team["Team 3"].pk}, HTTP_X_REQUESTED_WITH="fetch")
        self.assertEqual(ok.json()["ok"], True)
        bad = self.client.post(reverse("bracket_swap"), {"first": team["Team 1"].pk, "second": team["Team 1"].pk}, HTTP_X_REQUESTED_WITH="fetch")
        self.assertEqual((bad.status_code, bad.json()["ok"]), (400, False))
        self.assertNotContains(self.client.get(reverse("bracket")), "поменялись местами")  # no leftover flash message

    def test_organizer_picks_streamed_match(self):
        from arena.models import Match
        match = Match.objects.filter(tournament=self.t, team_a__isnull=False, team_b__isnull=False).exclude(resolution__in=("bye", "empty")).first()
        self.assertEqual(self.client.post(reverse("bracket_stream"), {"match": match.pk, "on": "1"}).status_code, 302)
        match.refresh_from_db()
        self.assertFalse(match.on_stream)  # visitors cannot
        self.client.force_login(self.staff)
        self.assertContains(self.client.get(reverse("bracket")), "○ стрим")
        ok = self.client.post(reverse("bracket_stream"), {"match": match.pk, "on": "1"}, HTTP_X_REQUESTED_WITH="fetch")
        self.assertTrue(ok.json()["on"])
        self.client.post(reverse("bracket_stream_url"), {"stream_url": "javascript:alert(1)"})
        self.t.refresh_from_db()
        self.assertEqual(self.t.stream_url, "")
        self.client.post(reverse("bracket_stream_url"), {"stream_url": "https://twitch.tv/cqc"})
        self.client.logout()
        self.assertContains(self.client.get(reverse("bracket")), "● СТРИМ")
        detail = self.client.get(reverse("match_detail", args=[match.pk]))
        self.assertContains(detail, "https://twitch.tv/cqc")
        self.assertContains(self.client.get(reverse("schedule")), "● Стрим")

    def test_trial_lobby_link_can_be_shared_with_another_organizer(self):
        from unittest import mock
        lobby = "a" * 24
        state = {"status": "room", "url": "https://s.mobilelegends.com/x", "open": True, "win_camp": 0, "blue_kills": 0, "red_kills": 0}
        self.client.force_login(self.staff)
        with mock.patch("arena.mlbb_lobby.current", return_value=state):
            opened = self.client.get(reverse("console_matches_lobby_test") + f"?id={lobby}")
            self.assertEqual(opened["Location"], "https://s.mobilelegends.com/x")
            self.assertContains(self.client.get(reverse("console_matches")), f"?id={lobby}")
        self.assertContains(self.client.get(reverse("bracket")), "Тест лобби MLBB")
