# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
import uuid

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from arena.console.tab_announcements import resolve_recipients
from arena.models import Participant, Team, Tournament
from arena.notification_models import Notification

User = get_user_model()


class Base(TestCase):
    def setUp(self):
        self.t = Tournament.objects.create()
        mk = lambda n, **kw: User.objects.create(username=n, **kw)
        self.staff = mk("org", is_staff=True)
        self.root = mk("root", is_staff=True, is_superuser=True)
        self.c1, self.c2, self.c3 = mk("c1"), mk("c2"), mk("c3")
        self.p1 = mk("p1")
        self.team1 = Team.objects.create(tournament=self.t, captain=self.c1, name="A", contact="x", status="confirmed")
        self.team2 = Team.objects.create(tournament=self.t, captain=self.c2, name="B", contact="x", status="confirmed",
                                         checked_in_at=timezone.now())
        self.team3 = Team.objects.create(tournament=self.t, captain=self.c3, name="C", contact="x", status="draft")
        Participant.objects.create(team=self.team1, tournament=self.t, account=self.p1, nickname="n", game_id="1", server_id="2")


class AnnouncementTests(Base):
    def test_recipients(self):
        ids = lambda a, **k: set(resolve_recipients(a, **k))
        self.assertEqual(ids("captains_submitted"), {self.c1.pk, self.c2.pk})
        self.assertEqual(ids("captains_confirmed"), {self.c1.pk, self.c2.pk})
        self.assertEqual(ids("captains_not_checked_in"), {self.c1.pk})
        self.assertEqual(ids("participants"), {self.p1.pk})
        self.assertEqual(ids("team", team_id=self.team1.pk), {self.c1.pk, self.p1.pk})
        self.assertEqual(ids("staff"), {self.staff.pk, self.root.pk})

    def _post(self, action, token, **extra):
        data = {"audience": "captains_confirmed", "title": "Привет", "body": "t", "path": "/schedule/",
                "action": action, "token": token}
        data.update(extra)
        return self.client.post(reverse("console_announcements"), data)

    def test_preview_send_and_idempotent(self):
        self.client.force_login(self.root)
        r = self._post("preview", "")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.context["preview"]["count"], 2)
        self.assertEqual(Notification.objects.count(), 0)
        token = str(uuid.uuid4())
        self._post("send", token)
        self.assertEqual(Notification.objects.filter(event_key__startswith=f"broadcast:{token}").count(), 2)
        self._post("send", token)
        self.assertEqual(Notification.objects.count(), 2)

    def test_history_counts(self):
        self.client.force_login(self.root)
        token = str(uuid.uuid4())
        self._post("send", token)
        Notification.objects.filter(user=self.c1).update(read_at=timezone.now())
        r = self.client.get(reverse("console_announcements"))
        row = r.context["history"][0]
        self.assertEqual((row["total"], row["read"]), (2, 1))
        self.assertEqual(self.client.get(reverse("console_announcements_detail", args=[token])).status_code, 200)

    def test_bad_path_rejected(self):
        self.client.force_login(self.staff)
        self._post("send", str(uuid.uuid4()), path="https://evil.example/")
        self.assertEqual(Notification.objects.count(), 0)


class UserTests(Base):
    def test_filters(self):
        self.client.force_login(self.staff)
        names = lambda **q: {u.username for u in self.client.get(reverse("console_users"), q).context["page"].object_list}
        self.assertEqual(names(staff="1"), {"org", "root"})
        self.assertEqual(names(captain="1"), {"c1", "c2", "c3"})
        self.assertEqual(names(participant="1"), {"p1"})
        self.assertEqual(names(q="c2"), {"c2"})
        self.assertEqual(names(superuser="1"), {"root"})

    def test_staff_forbidden_on_role_post(self):
        self.client.force_login(self.staff)
        r = self.client.post(reverse("console_users_action", args=[self.c1.pk]), {"op": "grant_staff"})
        self.assertEqual(r.status_code, 403)
        self.c1.refresh_from_db()
        self.assertFalse(self.c1.is_staff)

    def test_self_demotion_refused(self):
        self.client.force_login(self.root)
        self.client.post(reverse("console_users_action", args=[self.root.pk]), {"op": "revoke_staff"})
        self.root.refresh_from_db()
        self.assertTrue(self.root.is_staff)

    def test_grant_and_deactivate(self):
        self.client.force_login(self.root)
        self.client.post(reverse("console_users_action", args=[self.c1.pk]), {"op": "grant_staff"})
        self.client.post(reverse("console_users_action", args=[self.c2.pk]), {"op": "deactivate"})
        self.c1.refresh_from_db(); self.c2.refresh_from_db()
        self.assertTrue(self.c1.is_staff)
        self.assertFalse(self.c2.is_active)
        self.assertEqual(self.client.get(reverse("console_users_detail", args=[self.c1.pk])).status_code, 200)

    def test_superuser_flags_guarded(self):
        other = User.objects.create(username="r2", is_staff=True, is_superuser=True, is_active=True)
        self.client.force_login(self.root)
        self.client.post(reverse("console_users_action", args=[self.root.pk]), {"op": "deactivate"})
        self.root.refresh_from_db()
        self.assertTrue(self.root.is_active)
        self.client.post(reverse("console_users_action", args=[other.pk]), {"op": "revoke_staff"})
        other.refresh_from_db()
        self.assertFalse(other.is_staff)
