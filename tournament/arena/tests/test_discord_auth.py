# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from arena import discord_auth
from arena.identity import is_verified, verified_ids
from arena.models import DiscordIdentity, GameAccount, TelegramIdentity

ME = {"id": "123456789012345678", "username": "player", "global_name": "Игрок"}


@override_settings(DISCORD_CLIENT_ID="cid", DISCORD_CLIENT_SECRET="sec", PUBLIC_BASE_URL="https://cqc.kz", DEMO_MODE=True)
class DiscordAuthTests(TestCase):
    def begin(self, **data):
        r = self.client.post(reverse("discord_auth_begin"), data)
        self.assertEqual(r.status_code, 302)
        self.assertTrue(r["Location"].startswith("https://discord.com/oauth2/authorize?"))
        self.assertIn("scope=identify", r["Location"])
        self.assertIn("redirect_uri=https%3A%2F%2Fcqc.kz%2Fauth%2Fdiscord%2Fcallback%2F", r["Location"])
        return self.client.session[discord_auth.SESSION_KEY]["state"]

    def callback(self, state, me=ME):
        with mock.patch.object(discord_auth, "fetch_profile", return_value=me) as fetch:
            r = self.client.get(reverse("discord_auth_callback"), {"state": state, "code": "abc"})
        return r, fetch

    def test_login_creates_discord_only_account_and_signs_in(self):
        r, fetch = self.callback(self.begin())
        fetch.assert_called_once_with("abc")
        identity = DiscordIdentity.objects.get(discord_id=int(ME["id"]))
        self.assertEqual(identity.global_name, "Игрок")
        self.assertEqual(int(self.client.session["_auth_user_id"]), identity.user_id)
        self.assertRedirects(r, reverse("game_account"), fetch_redirect_response=False)
        self.assertFalse(identity.user.has_usable_password())
        self.assertTrue(is_verified(identity.user))

    def test_second_login_uses_the_same_account(self):
        self.callback(self.begin())
        self.client.logout()
        self.callback(self.begin())
        self.assertEqual(get_user_model().objects.filter(discord_identity__isnull=False).count(), 1)

    def test_listed_judge_gets_match_manager_on_sign_in(self):
        from arena.roles import is_match_manager
        with override_settings(DISCORD_JUDGE_IDS=frozenset({ME["id"]})):
            self.callback(self.begin())
        self.assertTrue(is_match_manager(DiscordIdentity.objects.get(discord_id=int(ME["id"])).user))
        other = {"id": "223456789012345678", "username": "x", "global_name": "X"}
        self.client.logout()
        self.callback(self.begin(), me=other)
        self.assertFalse(is_match_manager(DiscordIdentity.objects.get(discord_id=int(other["id"])).user))

    def test_wrong_or_missing_state_is_refused(self):
        self.begin()
        r, fetch = self.callback("forged")
        fetch.assert_not_called()
        self.assertNotIn("_auth_user_id", self.client.session)
        r, fetch = self.callback("")
        fetch.assert_not_called()

    def test_cancel_on_discord_side(self):
        state = self.begin()
        r = self.client.get(reverse("discord_auth_callback"), {"state": state, "error": "access_denied"})
        self.assertRedirects(r, reverse("login"), fetch_redirect_response=False)
        self.assertFalse(DiscordIdentity.objects.exists())

    def test_link_to_existing_account_and_conflict(self):
        user = get_user_model().objects.create(username="cap")
        TelegramIdentity.objects.create(user=user, telegram_id=55)
        self.client.force_login(user)
        self.callback(self.begin(purpose="link"))
        self.assertEqual(DiscordIdentity.objects.get().user_id, user.pk)
        other = get_user_model().objects.create(username="other")
        self.client.force_login(other)
        self.callback(self.begin(purpose="link"))  # same Discord already belongs to `cap`
        self.assertEqual(DiscordIdentity.objects.get().user_id, user.pk)
        self.assertFalse(DiscordIdentity.objects.filter(user=other).exists())

    def test_provider_failure_is_generic(self):
        state = self.begin()
        with mock.patch.object(discord_auth, "fetch_profile", side_effect=discord_auth.DiscordError("token exchange failed")):
            r = self.client.get(reverse("discord_auth_callback"), {"state": state, "code": "x"}, follow=True)
        self.assertContains(r, "Discord не ответил")
        self.assertNotContains(r, "token exchange")

    def test_verified_ids_accepts_either_identity(self):
        a = get_user_model().objects.create(username="a")
        b = get_user_model().objects.create(username="b")
        c = get_user_model().objects.create(username="c")
        TelegramIdentity.objects.create(user=a, telegram_id=1)
        DiscordIdentity.objects.create(user=b, discord_id=2)
        self.assertEqual(verified_ids([a.pk, b.pk, c.pk]), {a.pk, b.pk})

    @override_settings(DISCORD_CLIENT_ID="", DISCORD_CLIENT_SECRET="")
    def test_hidden_without_keys(self):
        r = self.client.get(reverse("login"))
        self.assertNotContains(r, "Войти через Discord")
        r = self.client.post(reverse("discord_auth_begin"))
        self.assertRedirects(r, reverse("login"), fetch_redirect_response=False)

    def test_button_on_login_page(self):
        self.assertContains(self.client.get(reverse("login")), "Войти через Discord")
