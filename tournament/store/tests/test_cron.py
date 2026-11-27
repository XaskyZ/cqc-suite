# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
from datetime import timedelta
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from arena.models import TelegramIdentity
from store import cron, services
from store.models import Order, OrderEvent, Product, StoreSettings

S = Order.Status


@override_settings(STORE_BOT_TOKEN="1:store", TELEGRAM_BOT_TOKEN="2:main", DEMO_MODE=False)
class CronTests(TestCase):
    def setUp(self):
        StoreSettings.objects.update_or_create(pk=1, defaults={"public_enabled": True})
        self.user = get_user_model().objects.create(username="b")
        TelegramIdentity.objects.create(user=self.user, telegram_id=42)
        self.p = Product.objects.create(code="x", base=1, price_kzt=100)
        self.order = services.create_order(user=self.user, items=[(self.p, 1)], game_id="1", zone_id="2")

    def post(self, secret=None):
        return self.client.post(reverse("store_cron_tick"), HTTP_X_CQC_CRON=cron.store_cron_secret() if secret is None else secret)

    def test_secret_required(self):
        self.assertEqual(self.post("nope").status_code, 403)

    def test_reminder_once_then_expiry(self):
        Order.objects.filter(pk=self.order.pk).update(expires_at=timezone.now() + timedelta(minutes=3))
        with mock.patch("store.notify._send") as send:
            r = self.post()
            self.post()
        self.assertEqual(r.json()["reminded"], 1)
        self.assertEqual(OrderEvent.objects.filter(order=self.order, action="reminded").count(), 1)
        self.assertIn("отменится", send.call_args_list[0].args[2])
        Order.objects.filter(pk=self.order.pk).update(expires_at=timezone.now() - timedelta(minutes=1))
        with mock.patch("store.notify._send"):
            self.assertEqual(self.post().json()["expired"], 1)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, S.EXPIRED)

    def test_tick_runs_tournament_notifications(self):
        with mock.patch("arena.notifications.queue_readiness_reminders", return_value=2) as q, \
                mock.patch("arena.notifications.send_pending_notifications", return_value={"sent": 0, "failed": 0, "disabled": True}):
            r = self.post()
        q.assert_called_once()
        self.assertEqual(r.json()["tournament"], {"queued": 2, "sent": 0, "delivery_disabled": True})

    def _league_match(self):
        from league.models import League, LeagueMatch, LeagueTeam, Season
        league = League.objects.create(season=Season.objects.create(name="S1"), tier="A")
        a = LeagueTeam.objects.create(league=league, name="A")
        b = LeagueTeam.objects.create(league=league, name="B")
        reported = timezone.now() - timedelta(hours=3)
        return LeagueMatch.objects.create(league=league, tour=1, home=a, away=b, scheduled_at=reported - timedelta(hours=1),
                                          status="reported", score_home=2, score_away=0, reported_by=a, reported_at=reported)

    def test_tick_confirms_league_results_end_to_end(self):
        m = self._league_match()
        r = self.post()
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["league"]["confirmed"], 1)
        m.refresh_from_db()
        self.assertEqual(m.status, "confirmed")

    def test_store_failure_does_not_stop_league(self):
        m = self._league_match()
        with mock.patch("store.cron.remind_unpaid", side_effect=RuntimeError("boom")):
            r = self.post()
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["reminded"], "failed")
        m.refresh_from_db()
        self.assertEqual(m.status, "confirmed")
