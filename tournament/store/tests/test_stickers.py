# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
from django.test import TestCase

from arena.models import BotState
from arena.telegram import TelegramError
from store import stickers


class FakeClient:
    METHODS = frozenset({"sendSticker", "getStickerSet", "sendMessage"})

    def __init__(self, fail_send=0, fail_set=False):
        self.calls, self.fail_send, self.fail_set = [], fail_send, fail_set

    def call(self, method, **kw):
        self.calls.append((method, kw))
        if method == "getStickerSet":
            if self.fail_set:
                raise TelegramError("x")
            return {"stickers": [{"file_id": "A", "emoji": "x"}, {"file_id": "B", "emoji": "🤑"}]}
        if method == "sendSticker" and self.fail_send:
            self.fail_send -= 1
            raise TelegramError("bad file")
        return {}

    def names(self):
        return [m for m, _ in self.calls]


class StickerTests(TestCase):
    def test_sent_and_cached(self):
        c = FakeClient()
        self.assertTrue(stickers.send(c, 5, "paid"))
        self.assertEqual(c.calls[-1][1]["sticker"], "B")
        self.assertEqual(BotState.objects.get(key="sticker:paid").value, "B")
        c.calls.clear()
        self.assertTrue(stickers.send(c, 5, "paid"))
        self.assertEqual(c.names(), ["sendSticker"])

    def test_failure_refreshes_then_gives_up(self):
        c = FakeClient(fail_send=1)
        BotState.objects.create(key="sticker:paid", value="OLD")
        self.assertTrue(stickers.send(c, 5, "paid"))
        self.assertEqual(BotState.objects.get(key="sticker:paid").value, "B")
        self.assertFalse(stickers.send(FakeClient(fail_send=5), 5, "delivered"))

    def test_no_pack_does_not_raise(self):
        self.assertFalse(stickers.send(FakeClient(fail_set=True), 5, "welcome"))

    def test_unavailable_method_or_group_chat(self):
        c = FakeClient()
        c.METHODS = frozenset({"sendMessage"})
        self.assertFalse(stickers.send(c, 5, "paid"))
        self.assertEqual(c.calls, [])
        self.assertFalse(stickers.send(FakeClient(), -100, "paid"))
