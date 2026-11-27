# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
from datetime import timedelta
from unittest.mock import Mock

from django.contrib.admin.models import CHANGE, LogEntry
from django.contrib.auth import get_user_model
from django.contrib.contenttypes.models import ContentType
from django.contrib.messages import get_messages
from django.core.exceptions import ValidationError
from django.db.models import QuerySet
from django.http import HttpResponse
from django.test import RequestFactory, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from arena.bracket import generate_bracket, swap_teams
from arena.feedback import Feedback
from arena.match_services import update_match_details
from arena.match_views import match_revision
from arena.middleware import RateLimitMiddleware
from arena.models import Match, MatchAudit, MatchReport, RateLimitBucket, Team
from arena.services import record_result
from arena.tests import test_brackets as bracket_fixture


@override_settings(DEMO_MODE=True, PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class A5Tests(TestCase):
    def setUp(self):
        users = get_user_model()
        self.staff = users.objects.create_user('judge-a5', is_staff=True)
        self.tournament, self.teams = bracket_fixture.IncompleteBracketTests.tournament_with_teams(self, 4)
        generate_bracket(self.tournament, self.staff)
        self.match = self.tournament.matches.get(key='W1-1')
        self.captain = self.match.team_a.captain
        self.client.force_login(self.staff)

    def post_match(self, url, data):
        return self.client.post(url, {'revision': match_revision(Match.objects.get(pk=self.match.pk)), **data})

    # A5.1
    def test_journal_links_answer_get(self):
        from arena.models import MatchReport
        report = MatchReport.objects.create(match=self.match, team=self.match.team_a, submitted_by=self.captain, kind='dispute', message='x')
        QuerySet.update(MatchReport.objects.filter(pk=report.pk),status='resolved', reviewed_by=self.staff, reviewed_at=timezone.now(), decision_reason='ok')
        MatchAudit.objects.create(match=self.match, actor=self.staff, action='details', before={}, after={})
        team = self.match.team_a
        team.checked_in_at, team.checked_in_by = timezone.now(), self.staff
        team.save()
        LogEntry.objects.create(user=self.staff, content_type=ContentType.objects.get_for_model(Team), object_id=str(team.pk),
                                object_repr='t', action_flag=CHANGE, change_message='changed')
        response = self.client.get(reverse('console_journal'), {'per': 200})
        self.assertEqual(response.status_code, 200)
        urls = {e['url'] for e in response.context['entries'] if e.get('url')}
        self.assertTrue(urls)
        for url in urls:
            self.assertNotEqual(self.client.get(url).status_code, 405, url)
        self.assertIn(reverse('match_edit', args=[self.match.pk]) + '#reports', urls)
        self.assertIn(reverse('console_teams_detail', args=[team.pk]), urls)
        self.assertTrue(report.pk)

    # A5.2
    def test_feedback_resolve_reopen_idempotent(self):
        item = Feedback.objects.create(user=self.captain, text='x')
        url = reverse('console_feedback_resolve', args=[item.pk])
        self.client.post(url, {'op': 'resolve'})
        item.refresh_from_db()
        first = item.resolved_at
        self.assertIsNotNone(first)
        self.client.post(url, {'op': 'resolve'})
        item.refresh_from_db()
        self.assertEqual(item.resolved_at, first)
        self.client.post(url, {'op': 'reopen'})
        item.refresh_from_db()
        self.assertIsNone(item.resolved_at)
        self.client.post(url, {'op': 'reopen'})
        item.refresh_from_db()
        self.assertIsNone(item.resolved_at)
        self.assertEqual(self.client.post(url, {}).status_code, 400)

    # A5.3
    def test_ready_deadline_after_start_rejected(self):
        # soft behaviour (W2-1): a later deadline is pulled to the start instead of failing
        start = timezone.now() + timedelta(days=3)
        match = update_match_details(self.match, self.staff, scheduled_at=start, ready_deadline=start + timedelta(hours=1), lobby_details='')
        self.assertEqual(match.ready_deadline, start)
        update_match_details(self.match, self.staff, scheduled_at=start, ready_deadline=start - timedelta(hours=1), lobby_details='')

    def test_correction_without_reason_shows_server_error(self):
        record_result(self.match, 2, 0, actor_user=self.staff)
        for reason in ('', '   '):
            response = self.post_match(reverse('match_edit', args=[self.match.pk]), {'action': 'correct', 'score_a': 0, 'score_b': 2, 'reason': reason})
            self.assertEqual(response.status_code, 200)
            self.assertContains(response, 'Обязательное поле')
        self.match.refresh_from_db()
        self.assertEqual(self.match.score_a, 2)

    # A5.4
    @override_settings(RATE_LIMIT_TRUST_VERCEL_IP=False)
    def test_429_is_html_and_window_not_extended(self):
        factory = RequestFactory()
        middleware = RateLimitMiddleware(Mock(side_effect=lambda r: HttpResponse('ok')))
        for _ in range(60):
            middleware(factory.post('/login/', REMOTE_ADDR='192.0.2.9'))
        response = middleware(factory.post('/login/', REMOTE_ADDR='192.0.2.9'))
        self.assertEqual(response.status_code, 429)
        self.assertIn('text/html', response['Content-Type'])
        self.assertContains(response, 'Слишком много попыток', status_code=429)
        self.assertContains(response, 'мин.', status_code=429)
        self.assertGreater(int(response['Retry-After']), 0)
        expires = RateLimitBucket.objects.get().expires_at
        for _ in range(3):
            middleware(factory.post('/login/', REMOTE_ADDR='192.0.2.9'))
        bucket = RateLimitBucket.objects.get()
        self.assertEqual(bucket.expires_at, expires)
        self.assertEqual(bucket.count, 61)

    # A5.5
    def test_error_shown_once_and_one_message_on_report(self):
        record_result(self.match, 2, 0, actor_user=self.staff)
        response = self.post_match(reverse('match_edit', args=[self.match.pk]), {'action': 'correct', 'score_a': 5, 'score_b': 5, 'reason': 'r'})
        shown = [m.message for m in get_messages(response.wsgi_request)]
        errors = response.context['correction_form'].non_field_errors()
        self.assertTrue(errors)
        self.assertEqual(shown, [])
        # report: success flash removed, one persistent notice remains
        match = self.tournament.matches.get(key='W1-2')
        self.client.force_login(match.team_a.captain)
        response = self.client.post(reverse('match_action', args=[match.pk]), {
            'revision': match_revision(match), 'action': 'report', 'kind': 'result', 'reported_score_a': 2, 'reported_score_b': 0, 'message': 'we won'}, follow=True)
        self.assertEqual(MatchReport.objects.filter(match=match).count(), 1)
        self.assertEqual(list(response.context['messages']), [])
        self.assertContains(response, 'Обращение передано судье', count=1)

    # A5.6
    def test_swap_teams_in_same_match_rejected(self):
        with self.assertRaisesMessage(ValidationError, 'Команды уже в одном матче'):
            swap_teams(self.tournament, self.match.team_a_id, self.match.team_b_id, self.staff)

    # A5.7
    def test_unplayed_titles_readable_and_played_hides_blocks(self):
        later = self.tournament.matches.exclude(source_a=None).first()
        self.assertIsNotNone(later)
        for name in ('match_detail', 'match_edit'):
            html = self.client.get(reverse(name, args=[later.pk])).content.decode()
            h1 = html.split('<h1>')[1].split('</h1>')[0]
            self.assertNotIn('Команда A', h1)
            self.assertIn('Победитель', h1)
        page = self.client.get(reverse('match_detail', args=[self.match.pk]))
        self.assertContains(page, 'Готовность команд')
        record_result(self.match, 2, 0, actor_user=self.staff)
        page = self.client.get(reverse('match_detail', args=[self.match.pk]))
        self.assertNotContains(page, 'Готовность команд')
        self.assertNotContains(page, 'Правила матч-дня')

    def test_console_lobby_form_carries_next(self):
        response = self.client.get(reverse('console_matches'))
        self.assertContains(response, 'name="next" value="/console/matches/"')
