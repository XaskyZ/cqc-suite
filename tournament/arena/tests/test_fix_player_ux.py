# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
from types import SimpleNamespace

from django.test import SimpleTestCase
from django.utils import timezone

from arena.match_forms import ReportForm
from arena.match_views import timezone_label
from arena.team_views import SLOTS_FULL_TEXT, fee_text


def _match(best_of=3):
    return SimpleNamespace(best_of=best_of, team_a=None, team_b=None)


class ReportFormTests(SimpleTestCase):
    def form(self, best_of=3, **data):
        base = {'kind': 'result', 'message': 'ok'}
        base.update(data)
        return ReportForm(base, match=_match(best_of))

    def test_valid_and_invalid_scores(self):
        self.assertTrue(self.form(reported_score_a=2, reported_score_b=1).is_valid())
        self.assertFalse(self.form(reported_score_a=3, reported_score_b=1).is_valid())
        self.assertFalse(self.form(reported_score_a=1, reported_score_b=1).is_valid())
        self.assertFalse(self.form(reported_score_a=2, reported_score_b=2).is_valid())
        self.assertTrue(self.form(1, reported_score_a=1, reported_score_b=0).is_valid())
        self.assertFalse(self.form(1, reported_score_a=2, reported_score_b=0).is_valid())

    def test_hint(self):
        self.assertIn('BO3: победитель выигрывает 2 карт', self.form().fields['reported_score_a'].help_text)

    def test_noshow_maps_to_dispute(self):
        form = self.form(kind='noshow', message='ждали 15 минут')
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data['kind'], 'dispute')
        self.assertTrue(form.cleaned_data['message'].startswith('Соперник не явился'))


class HelpersTests(SimpleTestCase):
    def test_timezone_label(self):
        self.assertEqual(timezone_label('Asia/Qyzylorda', timezone.now()), 'Qyzylorda (UTC+5)')
        self.assertEqual(timezone_label('bogus'), 'UTC')

    def test_fee_text(self):
        text = fee_text(SimpleNamespace(roster_size=5, reserves_pay=False, entry_fee_kzt=2200))
        self.assertIn('11 000', text)
        self.assertIn('2 200', text)
        self.assertEqual(SLOTS_FULL_TEXT, 'Все места в турнире заняты.')


from datetime import timedelta  # noqa: E402

from django.contrib.auth import get_user_model  # noqa: E402
from django.test import TestCase  # noqa: E402
from django.urls import reverse  # noqa: E402

from arena.bracket import generate_bracket  # noqa: E402
from arena.models import Payment, Team  # noqa: E402
from arena.tests import test_brackets  # noqa: E402


class CaptainContextTests(TestCase):
    tournament_with_teams = test_brackets.IncompleteBracketTests.tournament_with_teams

    def setUp(self):
        self.staff = get_user_model().objects.create(username='organizer', is_staff=True)
        self.tournament, self.teams = self.tournament_with_teams(4)
        self.tournament.checkin_opens_at = timezone.now() - timedelta(minutes=5)
        self.tournament.save()
        self.team = self.teams[0]
        self.client.force_login(self.team.captain)

    def test_checkin_open_warning_without_bracket(self):
        response = self.client.get(reverse('captain'))
        self.assertTrue(response.context['checkin_open'])
        self.assertFalse(response.context['checkin_closed'])
        self.assertContains(response, 'Без чек-ина команда не попадёт в сетку')
        self.assertIn('2 200', response.context['fee_explanation'])

    def test_checkin_closed_when_bracket_exists(self):
        from arena import checkin
        for team in self.teams[:2]:
            checkin.check_in(team, team.captain)
        generate_bracket(self.tournament, self.staff)
        self.client.force_login(self.teams[2].captain)
        response = self.client.get(reverse('captain'))
        self.assertTrue(response.context['checkin_closed'])
        self.assertContains(response, 'Чек-ин закрыт, команда не попала в сетку')

    def test_unpaid_players_listed(self):
        player = self.team.participants.filter(active=True).first()
        Payment.objects.filter(participant=player).update(status=Payment.Status.REJECTED)
        response = self.client.get(reverse('captain'))
        names = [p.nickname for p in response.context['unpaid_players']]
        self.assertTrue(player.payment.required)
        self.assertIn(player.nickname, names)
        self.assertContains(response, 'Не оплатили:')
        self.assertContains(response, 'Удалить игрока может только организатор')
