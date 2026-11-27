# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from arena.feedback import Feedback


class FeedbackTests(TestCase):
    def test_user_reports_and_staff_reads(self):
        User = get_user_model()
        user = User.objects.create(username="player")
        staff = User.objects.create(username="org", is_staff=True)
        self.assertEqual(self.client.get(reverse("feedback")).status_code, 302)
        self.client.force_login(user)
        self.assertContains(self.client.get(reverse("feedback")), "Что не так?")
        self.client.post(reverse("feedback"), {"step": "payment", "text": ""})
        self.assertFalse(Feedback.objects.exists())
        self.client.post(reverse("feedback"), {"step": "payment", "text": "Нет кнопки оплаты"})
        item = Feedback.objects.get()
        self.assertEqual((item.user, item.step), (user, "payment"))
        self.assertEqual(self.client.get(reverse("console_feedback")).status_code, 403)
        self.client.force_login(staff)
        self.assertContains(self.client.get(reverse("console_feedback")), "Нет кнопки оплаты")
        self.client.post(reverse("console_feedback_resolve", args=[item.pk]), {"op": "resolve"})
        item.refresh_from_db()
        self.assertIsNotNone(item.resolved_at)
