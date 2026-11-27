# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
from datetime import timedelta
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from arena import mlbb_lobby, services
from arena.models import Participant, Payment, PaymentAudit, Team, TelegramIdentity, Tournament
from arena.telegram import CashierBot

CASHIER = 100000001


class QuickApproveTests(TestCase):
    def setUp(self):
        users = get_user_model()
        self.staff = users.objects.create_user('quick-organizer', is_staff=True)
        self.plain = users.objects.create_user('quick-plain')
        starts = timezone.now() + timedelta(days=2)
        self.tournament = Tournament.objects.create(
            registration_open=True, terms_confirmed=True, rules='r', starts_at=starts,
            end_registration=starts - timedelta(hours=1), event_date=starts.date(), timezone_name='UTC',
            max_teams=8, roster_size=2, reserve_limit=0, reserves_pay=False,
            best_of=3, final_best_of=5, grand_final_reset=True)
        self.full = self.team('Full', 2, Payment.Status.REVIEW)
        self.partial = self.team('Partial', 2, Payment.Status.REVIEW)
        waiting = Payment.objects.filter(participant__team=self.partial).order_by('pk').last()
        Payment.objects.filter(pk=waiting.pk).update(status=Payment.Status.AWAITING, submitted_at=None)

    def team(self, name, players, status):
        captain = get_user_model().objects.create_user(f'cap-{name}')
        team = Team.objects.create(tournament=self.tournament, captain=captain, name=name, contact='c', status=Team.Status.PENDING)
        for n in range(players):
            user = captain if n == 0 else get_user_model().objects.create_user(f'{name}-{n}')
            TelegramIdentity.objects.create(user=user, telegram_id=1000 + user.pk, username=f'tg{user.pk}')
            player = Participant.objects.create(team=team, account=user, nickname=f'{name}{n}', game_id=f'{name}{n}',
                                                server_id='1', registration_confirmed=True)
            Payment.objects.create(participant=player, amount=10, status=status, submitted_at=timezone.now())
        return team

    def test_service_confirms_without_number_and_admits_complete_team_only(self):
        confirmed, admitted = services.approve_all_in_review(self.staff)
        self.assertEqual((confirmed, admitted), (3, ['Full']))
        self.full.refresh_from_db()
        self.partial.refresh_from_db()
        self.assertEqual(self.full.status, Team.Status.CONFIRMED)
        self.assertEqual(self.full.roster_checked_by_id, self.staff.pk)
        self.assertEqual(self.partial.status, Team.Status.PENDING)
        references = list(Payment.objects.filter(status=Payment.Status.CONFIRMED).values_list('bank_reference', flat=True))
        self.assertEqual(len(set(references)), 3)
        self.assertTrue(all(ref.startswith('БЕЗ НОМЕРА ОПЕРАЦИИ') for ref in references))
        self.assertEqual(PaymentAudit.objects.filter(to_status=Payment.Status.CONFIRMED, actor_user=self.staff).count(), 3)
        self.assertEqual(services.approve_all_in_review(self.staff), (0, []))

    def test_console_buttons_are_staff_only_and_work(self):
        payment = Payment.objects.filter(participant__team=self.full).order_by('pk').first()
        one = reverse('console_payments_approve', args=[payment.pk])
        everyone = reverse('console_payments_approve_all')
        self.client.force_login(self.plain)
        self.assertEqual(self.client.post(one).status_code, 403)
        self.assertEqual(self.client.post(everyone).status_code, 403)
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get(one).status_code, 405)
        page = self.client.get(reverse('console_payments'))
        self.assertContains(page, 'Подтвердить всех на проверке (3)')
        self.assertRedirects(self.client.post(one), reverse('console_payments'))
        payment.refresh_from_db()
        self.assertEqual(payment.status, Payment.Status.CONFIRMED)
        self.full.refresh_from_db()
        self.assertEqual(self.full.status, Team.Status.PENDING)
        self.client.post(everyone)
        self.full.refresh_from_db()
        self.assertEqual(self.full.status, Team.Status.CONFIRMED)
        self.assertFalse(Payment.objects.filter(status=Payment.Status.REVIEW).exists())

    @override_settings(TELEGRAM_CASHIER_ID=CASHIER, TELEGRAM_BOT_TOKEN='')
    def test_cashier_command_confirms_everything_and_outsider_cannot(self):
        client = mock.MagicMock()
        client.call.return_value = {'message_id': 1}
        bot = CashierBot(client)

        def message(user):
            return {'message': {'from': {'id': user}, 'chat': {'id': user, 'type': 'private'}, 'text': '/approve_all'}}

        bot.handle_update(message(99))
        self.assertEqual(Payment.objects.filter(status=Payment.Status.REVIEW).count(), 3)
        TelegramIdentity.objects.create(user=self.staff, telegram_id=CASHIER, username='cashier')
        bot.handle_update(message(CASHIER))
        self.assertFalse(Payment.objects.filter(status=Payment.Status.REVIEW).exists())
        self.assertIn('Full', client.call.call_args.kwargs['text'])
        self.full.refresh_from_db()
        self.assertEqual(self.full.status, Team.Status.CONFIRMED)

    def test_lobby_test_in_console(self):
        lobby = 'c' * 24
        state = {'status': 'create', 'url': mlbb_lobby.LINK_PREFIX + 'abc', 'open': True, 'win_camp': 0, 'blue_kills': 0, 'red_kills': 0}
        board = reverse('console_matches')
        link = reverse('console_matches_lobby_test')
        self.client.force_login(self.plain)
        self.assertEqual(self.client.get(link).status_code, 403)
        self.client.force_login(self.staff)
        self.assertRedirects(self.client.get(link), board)
        with mock.patch.object(mlbb_lobby, 'create', return_value=lobby) as create, mock.patch.object(mlbb_lobby, 'current', return_value=state):
            self.client.post(board, {'action': 'lobby_test'})
            create.assert_called_once()
            self.assertContains(self.client.get(board), 'Войти в тестовое лобби')
            response = self.client.get(link)
            self.assertEqual(response.status_code, 302)
            self.assertEqual(response['Location'], state['url'])
        with mock.patch.object(mlbb_lobby, 'current', return_value={**state, 'status': 'result'}):
            self.assertRedirects(self.client.get(link), board, fetch_redirect_response=False)


class CaptainPaysForTeamTests(QuickApproveTests):
    def test_captain_sends_every_open_fee_to_review_and_member_cannot(self):
        Payment.objects.filter(participant__team=self.full).update(status=Payment.Status.AWAITING, submitted_at=None)
        url = reverse('team_pay_all', args=[self.full.pk])
        member = Participant.objects.filter(team=self.full).exclude(account=self.full.captain).get().account
        self.client.force_login(member)
        self.assertEqual(self.client.post(url).status_code, 403)
        self.assertFalse(Payment.objects.filter(participant__team=self.full, status=Payment.Status.REVIEW).exists())
        from arena.rules import accept_rules, rules_version
        accept_rules(self.tournament, self.full.captain, rules_version(self.tournament), True)  # pay-all is behind the rules gate
        self.client.force_login(self.full.captain)
        page = self.client.get(reverse('captain'))
        self.assertContains(page, 'Я оплатил за всю команду — 20 ₸')
        self.assertRedirects(self.client.post(url), reverse('captain'))
        self.assertEqual(Payment.objects.filter(participant__team=self.full, status=Payment.Status.REVIEW).count(), 2)
        self.assertNotContains(self.client.get(reverse('captain')), 'Я оплатил за всю команду')
        self.assertEqual(services.approve_all_in_review(self.staff)[1], ['Full'])
