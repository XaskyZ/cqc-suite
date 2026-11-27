# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
from datetime import timedelta
from pathlib import Path
from unittest.mock import Mock

from django.contrib.auth import get_user_model
from django.http import HttpResponse
from django.test import RequestFactory, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from arena import team_services
from arena.bracket import generate_bracket
from arena.match_services import update_match_details
from arena.middleware import RateLimitMiddleware
from arena.models import Match, MatchAudit, MatchReport, Participant, Team, TelegramIdentity, Tournament
from arena.tests import test_brackets as bracket_fixture

ROOT = Path(__file__).resolve().parents[2]


@override_settings(DEMO_MODE=True, PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class W2ArenaTests(TestCase):
    def setUp(self):
        users = get_user_model()
        self.staff = users.objects.create_user('judge-w2', is_staff=True, is_superuser=True)
        self.tournament, self.teams = bracket_fixture.IncompleteBracketTests.tournament_with_teams(self, 4)
        generate_bracket(self.tournament, self.staff)
        self.match = self.tournament.matches.get(key='W1-1')
        self.client.force_login(self.staff)

    # 1
    def test_stale_deadline_cleared_on_earlier_start(self):
        base = self.tournament.starts_at
        update_match_details(self.match, self.staff, scheduled_at=None, ready_deadline=base + timedelta(days=5), lobby_details='')
        response = self.client.post(reverse('console_matches'), {
            'action': 'bulk', 'round': f'{self.match.bracket}:{self.match.round}',
            'start': (base + timedelta(days=1)).strftime('%Y-%m-%dT%H:%M'), 'interval': '0'}, follow=True)
        self.match.refresh_from_db()
        self.assertIsNone(self.match.ready_deadline)
        self.assertContains(response, 'был позже нового начала — снят')
        self.assertTrue(MatchAudit.objects.filter(match=self.match, action='details').exists())

    def test_typed_later_deadline_pulled_to_start_and_lobby_never_fails(self):
        start = self.tournament.starts_at + timedelta(days=1)
        match = update_match_details(self.match, self.staff, scheduled_at=start, ready_deadline=start + timedelta(hours=2), lobby_details='')
        self.assertEqual(match.ready_deadline, start)
        self.assertIn('приравнен', match.deadline_note)
        Match.objects.filter(pk=self.match.pk).update(ready_deadline=start + timedelta(days=1))
        response = self.client.post(reverse('console_matches'), {'action': 'lobby', 'match_id': self.match.pk, 'lobby_details': 'ID 1'}, follow=True)
        self.match.refresh_from_db()
        self.assertEqual(self.match.lobby_details, 'ID 1')
        self.assertIsNone(self.match.ready_deadline)
        self.assertNotContains(response, 'notice-error')

    # 2
    @override_settings(RATE_LIMIT_TRUST_VERCEL_IP=False)
    def test_auth_limit_60_and_polling_excluded(self):
        factory = RequestFactory()
        middleware = RateLimitMiddleware(Mock(side_effect=lambda r: HttpResponse('ok')))
        for _ in range(100):
            self.assertEqual(middleware(factory.post('/auth/telegram/status/', REMOTE_ADDR='192.0.2.50')).status_code, 200)
        for _ in range(60):
            self.assertEqual(middleware(factory.post('/login/', REMOTE_ADDR='192.0.2.50')).status_code, 200)
        self.assertEqual(middleware(factory.post('/login/', REMOTE_ADDR='192.0.2.50')).status_code, 429)

    # 3
    def test_create_team_hidden_for_unverified(self):
        user = get_user_model().objects.create_user('plain-w2')
        self.client.force_login(user)
        response = self.client.get(reverse('game_account'))
        self.assertNotContains(response, 'Создать команду')
        self.assertContains(response, 'привяжите Telegram или Discord')
        TelegramIdentity.objects.create(user=user, telegram_id=777001)
        self.assertContains(self.client.get(reverse('game_account')), 'Создать команду')

    # 4
    def test_login_store_heading(self):
        self.client.logout()
        self.assertContains(self.client.get('/login/?next=/store/'), 'Вход в CQC Store')
        self.assertNotContains(self.client.get('/login/?next=/captain/'), 'Вход в CQC Store')

    # 5
    def test_checkin_notice_for_unadmitted_team(self):
        Tournament.objects.filter(pk=self.tournament.pk).update(checkin_opens_at=timezone.now() + timedelta(days=1))
        team = self.teams[0]
        Team.objects.filter(pk=team.pk).update(status='pending')
        self.client.force_login(team.captain)
        self.assertContains(self.client.get(reverse('captain')), 'Чек-ин откроется после допуска команды')
        Team.objects.filter(pk=team.pk).update(status='confirmed')
        self.assertNotContains(self.client.get(reverse('captain')), 'Чек-ин откроется после допуска команды')

    # 6
    def test_report_inline_decision(self):
        report = MatchReport.objects.create(match=self.match, team=self.match.team_a, submitted_by=self.match.team_a.captain, kind='dispute', message='Нужна проверка')
        page = self.client.get(reverse('match_report_queue'))
        self.assertContains(page, reverse('match_report_review', args=[report.pk]))
        response = self.client.post(reverse('match_report_review', args=[report.pk]), {'status': 'rejected', 'reason': 'Нет доказательств', 'next': 'queue'})
        self.assertRedirects(response, reverse('match_report_queue'))
        report.refresh_from_db()
        self.assertEqual(report.status, 'rejected')
        self.assertTrue(MatchAudit.objects.filter(match=self.match, action='report_review').exists())
        again = self.client.post(reverse('match_report_review', args=[report.pk]), {'status': 'resolved', 'reason': 'x', 'next': 'queue'})
        self.assertEqual(again.status_code, 200)  # already reviewed: the stale decision is refused

    # 7
    def test_organizer_groups_draft_teams(self):
        Team.objects.filter(pk__in=[t.pk for t in self.teams[:2]]).update(status='draft')
        html = self.client.get(reverse('organizer')).content.decode()
        self.assertEqual(html.count('Капитаны собирают состав'), 1)
        self.assertNotIn('Капитан собирает состав.', html)
        self.assertIn('<summary>Действия</summary>', (ROOT / 'templates/arena/organizer.html').read_text(encoding='utf-8'))

    # 8
    def test_console_captions_and_rules_label(self):
        page = self.client.get(reverse('console_system'))
        for text in ('Досылает неотправленные', 'игроков, деньги и составы не трогает', 'демо-база без реальных платежей'):
            self.assertContains(page, text)
        from arena.rule_models import RulesAcceptance
        from arena.rules import rules_version
        user = self.teams[0].captain
        RulesAcceptance.objects.create(tournament=self.tournament, user=user, version=rules_version(self.tournament), snapshot={})
        self.assertContains(self.client.get(reverse('console_users_detail', args=[user.pk])), 'Текущая редакция')
        RulesAcceptance.objects.create(tournament=self.tournament, user=user, version='0' * 64, snapshot={})
        self.assertContains(self.client.get(reverse('console_users_detail', args=[user.pk])), 'Прежняя редакция')

    # 9
    def test_neutral_wording_and_named_unconfirmed(self):
        for path in ('arena/views.py', 'arena/team_views.py'):
            self.assertNotIn('проверку кассиру', (ROOT / path).read_text(encoding='utf-8'))
        team = self.teams[0]
        Participant.objects.filter(team=team).update(registration_confirmed=False)
        player = Participant.objects.get(team=team)
        self.assertTrue(any(player.nickname in e for e in team_services.submission_errors(team)))
        self.client.force_login(self.teams[1].captain)
        page = self.client.get(reverse('participant', args=[player.token]))
        self.assertContains(page, 'свяжитесь с капитаном')
