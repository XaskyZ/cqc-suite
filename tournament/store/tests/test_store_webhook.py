# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
import json
from unittest import mock

from django.test import TestCase, override_settings
from django.urls import reverse

from store import notify
from store.models import StoreSettings
from store.webhook import StoreBotClient, store_webhook_secret

TOKEN = "123:TEST-store-token"


@override_settings(STORE_BOT_TOKEN=TOKEN)
class StoreWebhookTests(TestCase):
    def post(self, update, secret=None):
        return self.client.post(reverse("store_telegram_webhook"), json.dumps(update), content_type="application/json",
                                HTTP_X_TELEGRAM_BOT_API_SECRET_TOKEN=store_webhook_secret() if secret is None else secret)

    def start(self, update_id=1):
        return {"update_id": update_id, "message": {"message_id": 1, "from": {"id": 777}, "chat": {"id": 777, "type": "private"}, "text": "/start"}}

    def test_wrong_secret_is_refused(self):
        with mock.patch.object(StoreBotClient, "call") as call:
            self.assertEqual(self.post(self.start(), secret="nope").status_code, 403)
        call.assert_not_called()

    def test_start_shows_the_shop_once_per_update(self):
        with mock.patch.object(StoreBotClient, "call") as call:
            self.assertEqual(self.post(self.start()).status_code, 200)
            self.assertEqual(self.post(self.start()).status_code, 200)  # Telegram retry: not handled twice
        self.assertEqual(call.call_count, 1)
        method, payload = call.call_args.args[0], call.call_args.kwargs
        self.assertEqual(method, "sendMessage")
        self.assertIn("закрыт", payload["text"])  # closed preview: a new Telegram user is told so
        StoreSettings.objects.update_or_create(pk=1, defaults={"public_enabled": True})
        with mock.patch.object(StoreBotClient, "call") as call:
            self.post(self.start(2))
        self.assertEqual(call.call_args.kwargs["reply_markup"]["inline_keyboard"][0][0]["callback_data"], "sh:cat")

    def test_deep_link_goes_to_the_shop_flow(self):
        update = self.start(5)
        update["message"]["text"] = "/start shop"
        with mock.patch.object(StoreBotClient, "call") as call:
            self.post(update)
        self.assertIn("закрыт", call.call_args.kwargs["text"])

    def test_notifications_use_the_store_bot(self):
        self.assertIsInstance(notify.make_client(), StoreBotClient)

    @override_settings(STORE_BOT_TOKEN="")
    def test_without_token_the_endpoint_is_off(self):
        self.assertEqual(self.post(self.start(), secret="").status_code, 503)


@override_settings(STORE_BOT_TOKEN=TOKEN, TELEGRAM_BOT_TOKEN="1:main")
class StoreBotFallbackTests(TestCase):
    def test_person_who_never_started_the_store_bot_hears_from_the_tournament_bot(self):
        from arena.telegram import TelegramError
        with mock.patch.object(StoreBotClient, "call", side_effect=TelegramError("chat not found")), \
                mock.patch.object(notify.StoreClient, "call") as main:
            notify._send(notify.make_client(), 42, "hi")
        main.assert_called_once()
        self.assertEqual(main.call_args.kwargs["chat_id"], 42)

    def test_store_bot_success_does_not_duplicate(self):
        with mock.patch.object(StoreBotClient, "call") as store, mock.patch.object(notify.StoreClient, "call") as main:
            notify._send(notify.make_client(), 42, "hi")
        store.assert_called_once()
        main.assert_not_called()
