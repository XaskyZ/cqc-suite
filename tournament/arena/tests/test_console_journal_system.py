# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
import csv
import io
from datetime import timedelta
from unittest import mock

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db.models import QuerySet
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from arena.models import Match, MatchAudit, Participant, Payment, PaymentAudit, Team, Tournament


def set_time(model, pk, field, value):
    QuerySet.update(model.objects.filter(pk=pk), **{field: value})


class JournalSystemTests(TestCase):
    def setUp(self):
        U = get_user_model()
        self.t = Tournament.objects.create()
        self.staff = U.objects.create(username="org", is_staff=True)
        self.root = U.objects.create(username="root", is_staff=True, is_superuser=True)
        self.cap = U.objects.create(username="cap")
        self.team = Team.objects.create(tournament=self.t, captain=self.cap, name="Alpha", status=Team.Status.CONFIRMED)
        player = Participant.objects.create(team=self.team, nickname="p1", game_id="1", server_id="2")
        pay = Payment.objects.create(participant=player)
        now = timezone.now()
        self.pa = PaymentAudit.objects.create(payment=pay, actor_user=self.staff, from_status="review", to_status="confirmed", reason="ok-payment")
        set_time(PaymentAudit, self.pa.pk, "created_at", now - timedelta(hours=3))
        self.team.checked_in_at = now - timedelta(hours=2)
        self.team.checked_in_by = self.cap
        self.team.save()
        match = Match.objects.create(tournament=self.t, key="U1", bracket="upper", round=1, index=1, best_of=1)
        ma = MatchAudit.objects.create(match=match, actor=self.root, action="score", before={"score_a": 0}, after={"score_a": 2})
        set_time(MatchAudit, ma.pk, "created_at", now - timedelta(hours=1))

    def test_staff_only(self):
        self.assertEqual(self.client.get(reverse("console_journal")).status_code, 302)
        self.client.force_login(self.cap)
        self.assertEqual(self.client.get(reverse("console_journal")).status_code, 403)

    def test_merge_order_and_diff(self):
        self.client.force_login(self.staff)
        r = self.client.get(reverse("console_journal"))
        self.assertEqual(r.status_code, 200)
        entries = r.context["entries"]
        self.assertEqual([e["type"] for e in entries], ["match", "checkin", "payment"])
        self.assertIn("score_a: 0 → 2", entries[0]["summary"])

    def test_filters_and_csv(self):
        self.client.force_login(self.staff)
        url = reverse("console_journal")
        self.assertEqual([e["type"] for e in self.client.get(url, {"type": "payment"}).context["entries"]], ["payment"])
        self.assertEqual([e["type"] for e in self.client.get(url, {"actor": "root"}).context["entries"]], ["match"])
        self.assertEqual([e["type"] for e in self.client.get(url, {"q": "ok-payment"}).context["entries"]], ["payment"])
        future = (timezone.now() + timedelta(days=2)).strftime("%Y-%m-%d")
        self.assertEqual(self.client.get(url, {"date_from": future}).context["entries"], [])
        r = self.client.get(url, {"export": "csv", "type": "checkin"})
        self.assertIn("text/csv", r["Content-Type"])
        rows = list(csv.reader(io.StringIO(r.content.decode("utf-8-sig"))))
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[1][1], "Чек-ин")

    def test_system_renders_without_secrets(self):
        self.client.force_login(self.root)
        with self.settings(TELEGRAM_BOT_TOKEN="123456:SECRET-TOKEN-XYZ", TELEGRAM_WEBHOOK_SECRET="whsecret-abc"):
            r = self.client.get(reverse("console_system"))
        self.assertEqual(r.status_code, 200)
        html = r.content.decode()
        for secret in (settings.SECRET_KEY, "SECRET-TOKEN-XYZ", "whsecret-abc"):
            self.assertNotIn(secret, html)
        self.assertContains(r, "Доставить очередь кассира")
        self.client.force_login(self.staff)
        self.assertNotContains(self.client.get(reverse("console_system")), "Доставить очередь кассира")

    def test_maintenance_requires_superuser(self):
        names = ["console_system_deliver_outbox", "console_system_purge_limits", "console_system_clear_sessions"]
        self.client.force_login(self.staff)
        for n in names:
            self.assertEqual(self.client.post(reverse(n)).status_code, 403, n)
        self.client.force_login(self.root)
        with mock.patch("arena.telegram.deliver_pending_outbox") as deliver:
            for n in names:
                self.assertRedirects(self.client.post(reverse(n)), reverse("console_system"), fetch_redirect_response=False)
            deliver.assert_called_once()
        self.assertEqual(self.client.get(reverse("console_system_purge_limits")).status_code, 405)
