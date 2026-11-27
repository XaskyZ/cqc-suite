# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
"""Audit A2: lock order, rules gate for pay-all, captain counters and toasts."""
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from arena import services
from arena.models import GameAccount, Participant, Payment, Team, Tournament
from arena.tests.test_quick_approve import QuickApproveTests


class PayAllTests(QuickApproveTests):
    def accept(self):
        from arena.rules import accept_rules, rules_version
        accept_rules(self.tournament, self.full.captain, rules_version(self.tournament), True)

    def _open(self):
        Payment.objects.filter(participant__team=self.full).update(status=Payment.Status.AWAITING, submitted_at=None)

    def test_lock_order_tournament_then_team(self):
        self._open()
        calls = []
        orig_t, orig_m = Tournament.objects.select_for_update, Team.objects.select_for_update

        def spy(name, orig):
            def inner(*a, **k):
                calls.append(name)
                return orig(*a, **k)
            return inner
        with mock.patch.object(Tournament.objects, 'select_for_update', side_effect=spy('tournament', orig_t)), \
                mock.patch.object(Team.objects, 'select_for_update', side_effect=spy('team', orig_m)):
            sent = services.submit_team_payments(self.full, self.full.captain)
        self.assertEqual(len(sent), 2)
        self.assertEqual(calls[0], 'tournament')
        self.assertLess(calls.index('tournament'), calls.index('team'))

    def test_pay_all_moves_fees_to_review(self):
        self._open()
        self.accept()
        self.client.force_login(self.full.captain)
        self.client.post(reverse('team_pay_all', args=[self.full.pk]))
        self.assertEqual(Payment.objects.filter(participant__team=self.full, status=Payment.Status.REVIEW).count(), 2)

    def test_pay_all_blocked_without_rules_acceptance(self):
        self._open()
        cap = self.full.captain
        GameAccount.objects.create(user=cap, nickname='Cap', game_id='999', server_id='1')
        self.client.force_login(cap)
        response = self.client.post(reverse('team_pay_all', args=[self.full.pk]))
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response['Location'].startswith(reverse('rules')))
        self.assertFalse(Payment.objects.filter(participant__team=self.full, status=Payment.Status.REVIEW).exists())

    def test_counters_unpaid_vs_review(self):
        pays = list(Payment.objects.filter(participant__team=self.full).order_by('pk'))
        Payment.objects.filter(pk=pays[0].pk).update(status=Payment.Status.AWAITING)
        Payment.objects.filter(pk=pays[1].pk).update(status=Payment.Status.REVIEW)
        self.accept()
        self.client.force_login(self.full.captain)
        response = self.client.get(reverse('captain'))
        self.assertEqual(len(response.context['unpaid_players']), 1)
        self.assertEqual(len(response.context['review_players']), 1)
        self.assertEqual(len(response.context['open_fees']), 1)
        self.assertContains(response, 'Не оплатили: 1')
        self.assertContains(response, 'На проверке: 1')
        self.assertContains(response, 'Не оплачено взносов: 1')
        self._open()
        self.client.post(reverse('team_pay_all', args=[self.full.pk]))
        response = self.client.get(reverse('captain'))
        self.assertEqual(len(response.context['unpaid_players']), 0)
        self.assertEqual(len(response.context['review_players']), 2)
        self.assertNotContains(response, 'Не оплатили:')
        self.assertContains(response, 'На проверке: 2')


class RulesPageTests(TestCase):
    def test_two_tournaments_rules_page_ok(self):
        Tournament.objects.create(rules='a')
        Tournament.objects.create(rules='b')
        self.assertEqual(self.client.get(reverse('rules')).status_code, 200)

    def test_no_tournament_404(self):
        self.assertEqual(self.client.get(reverse('rules')).status_code, 404)


class ToastTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user('toast-cap')
        from arena.models import TelegramIdentity
        TelegramIdentity.objects.create(user=self.user, telegram_id=777001, username='toastcap')
        self.tournament = Tournament.objects.create(rules='r', registration_open=True, terms_confirmed=True)
        self.team = Team.objects.create(tournament=self.tournament, captain=self.user, name='T', contact='Telegram: @t', status='draft')
        self.player = Participant.objects.create(team=self.team, account=self.user, nickname='N', game_id='1', server_id='1')
        Payment.objects.create(participant=self.player, amount=10)
        self.client.force_login(self.user)

    def msgs(self, response):
        return [str(m) for m in response.context['messages']]

    def test_lane_message(self):
        r = self.client.post(reverse('team_set_lane', args=[self.team.pk, self.player.pk]), {'lane': ''}, follow=True)
        self.assertEqual(self.msgs(r), ['Позиция игрока сохранена.'])

    def test_rotate_message(self):
        r = self.client.post(reverse('team_rotate_invite', args=[self.team.pk]), follow=True)
        self.assertEqual(self.msgs(r), ['Новая ссылка-приглашение создана. Старая ссылка больше не работает — отправьте игрокам новую.'])

    def test_details_message(self):
        r = self.client.post(reverse('team_update_details', args=[self.team.pk]), {'name': 'Новое имя', 'telegram_contact': '@abc_def', 'discord_contact': 'abc#1'}, follow=True)
        self.assertIn('Название и контакты сохранены.', self.msgs(r))
