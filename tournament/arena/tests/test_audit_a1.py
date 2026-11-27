# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
"""Audit wave 1, block A1 (arena side): role separation, honest 403 texts, visible payment-review errors,
no 500 on the participant page without a valid Kaspi link."""
from datetime import timedelta
from unittest import mock

from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser, Group
from django.core.exceptions import PermissionDenied
from django.test import RequestFactory, TestCase
from django.urls import reverse
from django.utils import timezone

from arena import views
from arena.models import Participant, Payment, Team, TelegramIdentity, Tournament
from league.board import can_edit_all, editable_team_ids
from league.models import BoardTeam

User = get_user_model()


def make_tournament():
    starts = timezone.now() + timedelta(days=2)
    return Tournament.objects.create(
        registration_open=True, terms_confirmed=True, rules='r', starts_at=starts,
        end_registration=starts - timedelta(hours=1), event_date=starts.date(), timezone_name='UTC',
        max_teams=8, roster_size=2, reserve_limit=0, reserves_pay=False, best_of=3, final_best_of=5, grand_final_reset=True)


def make_player(tournament, status=Payment.Status.AWAITING):
    captain = User.objects.create_user(f'cap{User.objects.count()}')
    TelegramIdentity.objects.create(user=captain, telegram_id=5000 + captain.pk)
    team = Team.objects.create(tournament=tournament, captain=captain, name=f'T{captain.pk}', contact='c', status=Team.Status.PENDING)
    player = Participant.objects.create(team=team, account=captain, nickname='nick', game_id=str(100 + captain.pk), server_id='1',
                                        registration_confirmed=True)
    Payment.objects.create(participant=player, amount=10, status=status,
                           submitted_at=timezone.now() if status == Payment.Status.REVIEW else None)
    return player


class StoreOperatorIsNotOrganizerTests(TestCase):
    """A1.1: the store_operator group alone opens no tournament console, organizer panel, match editing or judging."""

    def setUp(self):
        make_tournament()
        self.op = User.objects.create_user('op')
        self.op.groups.add(Group.objects.get_or_create(name='store_operator')[0])
        BoardTeam.objects.create(key='rize', name='Rize')

    def test_operator_gets_403_on_console_organizer_and_match_editing(self):
        self.client.force_login(self.op)
        for url in ('/console/overview/', '/console/payments/', '/console/users/', '/organizer/', '/organizer/match-reports/',
                    '/organizer/match/1/', '/console/league/'):
            self.assertEqual(self.client.get(url).status_code, 403, url)
        self.assertEqual(self.client.get(reverse('store_admin'), follow=True).status_code, 200)

    def test_operator_is_not_a_board_judge(self):
        self.assertFalse(can_edit_all(self.op))
        self.assertEqual(editable_team_ids(self.op), set())

    def test_operator_navigation_links_to_store_desk_not_console(self):
        self.client.force_login(self.op)
        page = self.client.get('/rules/').content.decode()
        self.assertIn(f'href="{reverse("store_admin")}"', page)
        self.assertNotIn(f'href="{reverse("console")}"', page)


class GrantStoreTouchesOnlyTheGroupTests(TestCase):
    """A1.1/A1.3: console grant/revoke changes only the store_operator group; a superuser grants without being in it."""

    def setUp(self):
        self.root = User.objects.create_user('root', is_staff=True, is_superuser=True)
        self.client.force_login(self.root)

    def post(self, target, op):
        return self.client.post(reverse('console_users_action', args=[target.pk]), {'op': op})

    def test_grant_does_not_set_is_staff(self):
        target = User.objects.create_user('buyer')
        self.post(target, 'grant_store')
        target.refresh_from_db()
        self.assertTrue(target.groups.filter(name='store_operator').exists())
        self.assertFalse(target.is_staff)

    def test_revoke_keeps_existing_organizer_flag(self):
        organizer = User.objects.create_user('org', is_staff=True)
        self.post(organizer, 'grant_store')
        self.post(organizer, 'revoke_store')
        organizer.refresh_from_db()
        self.assertFalse(organizer.groups.filter(name='store_operator').exists())
        self.assertTrue(organizer.is_staff)  # never mass-removed: the organizer stays an organizer

    def test_organizer_cannot_grant(self):
        organizer = User.objects.create_user('org2', is_staff=True)
        target = User.objects.create_user('t')
        self.client.force_login(organizer)
        self.assertEqual(self.post(target, 'grant_store').status_code, 403)
        self.assertFalse(target.groups.exists())


class ForbiddenTextTests(TestCase):
    """A1.4: the 403 page shows the reason of the refusal, or a neutral text; never "only for the organizer" to everyone."""

    def test_reason_from_permission_denied_is_shown(self):
        request = RequestFactory().get('/x/')
        request.user = AnonymousUser()
        response = views.forbidden(request, PermissionDenied('Сообщить об оплате может только участник.'))
        self.assertEqual(response.status_code, 403)
        self.assertContains(response, 'Сообщить об оплате может только участник.', status_code=403)
        self.assertNotContains(response, 'уполномоченному организатору', status_code=403)

    def test_neutral_text_without_reason(self):
        request = RequestFactory().get('/x/')
        request.user = AnonymousUser()
        response = views.forbidden(request, PermissionDenied())
        self.assertContains(response, views.FORBIDDEN_DEFAULT, status_code=403)

    def test_store_admin_refusal_for_organizer_names_the_store(self):
        make_tournament()
        self.client.force_login(User.objects.create_user('org', is_staff=True))
        response = self.client.get(reverse('store_admin'))
        self.assertContains(response, 'операторам магазина', status_code=403)
        self.assertNotContains(response, 'уполномоченному организатору', status_code=403)

    def test_participant_claim_permission_denied_becomes_a_message(self):
        player = make_player(make_tournament())
        self.client.force_login(User.objects.create_user('other'))
        with mock.patch('arena.game_accounts.claim_participant', side_effect=PermissionDenied('Это место уже связано с другим участником.')):
            response = self.client.post(reverse('participant_claim', args=[player.token]), {'accept_identity': 'on'}, follow=True)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Это место уже связано с другим участником.')


class PaymentReviewErrorsAreVisibleTests(TestCase):
    """A1.5: a decision on a fee that is not under review is refused with a visible message, never silently."""

    def setUp(self):
        self.tournament = make_tournament()
        self.staff = User.objects.create_user('staff', is_staff=True)
        self.client.force_login(self.staff)

    def test_awaiting_payment_decision_shows_error_and_changes_nothing(self):
        payment = make_player(self.tournament).payment
        url = reverse('review_payment', args=[payment.pk])
        page = self.client.get(url)
        self.assertContains(page, 'Решение сейчас недоступно')
        response = self.client.post(url, {'decision': 'reject', 'reason': 'тест', 'submission': ''})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Решение не сохранено')
        payment.refresh_from_db()
        self.assertEqual(payment.status, Payment.Status.AWAITING)

    def test_review_payment_still_works(self):
        payment = make_player(self.tournament, Payment.Status.REVIEW).payment
        response = self.client.post(reverse('review_payment', args=[payment.pk]),
                                    {'decision': 'approve', 'submission': payment.submitted_at.isoformat()})
        self.assertEqual(response.status_code, 302)
        payment.refresh_from_db()
        self.assertEqual(payment.status, Payment.Status.CONFIRMED)

    def test_stale_submission_error_is_rendered(self):
        payment = make_player(self.tournament, Payment.Status.REVIEW).payment
        response = self.client.post(reverse('review_payment', args=[payment.pk]), {'decision': 'approve', 'submission': 'old'})
        self.assertContains(response, 'Заявка изменилась')


class ParticipantPageWithoutKaspiLinkTests(TestCase):
    """A1.6: an empty or broken Kaspi link never turns the personal page into a 500."""

    def test_participant_page_renders_without_valid_kaspi_url(self):
        tournament = make_tournament()
        player = make_player(tournament)
        for bad in ('', 'http://evil.example/pay'):
            Tournament.objects.filter(pk=tournament.pk).update(kaspi_url=bad)
            response = self.client.get(reverse('participant', args=[player.token]))
            self.assertEqual(response.status_code, 200, bad)
            self.assertNotContains(response, 'Открыть Kaspi')
