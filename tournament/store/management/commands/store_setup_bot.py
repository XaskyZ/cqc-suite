# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
from django.conf import settings
from django.core.management.base import BaseCommand

from arena.models import TelegramIdentity
from arena.telegram import TelegramError
from store.access import is_store_operator
from store.models import StoreSettings
from store.notify import StoreClient, make_client

CUSTOMER_COMMANDS = [
    {"command": "diamonds", "description": "Купить алмазы"},
    {"command": "myorders", "description": "Мои заказы"},
]
STAFF_COMMANDS = CUSTOMER_COMMANDS + [
    {"command": "shop", "description": "Магазин и Mini App"},
    {"command": "orders", "description": "Последние заказы"},
    {"command": "queue", "description": "Очередь закупки"},
]


class Command(BaseCommand):
    help = "Кнопка Mini App «Магазин» и список команд бота для админов/операторов (+ клиентские команды при открытом магазине)."

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true")
        parser.add_argument("--reset", action="store_true", help="Вернуть меню по умолчанию")

    def handle(self, *args, **opts):
        url = settings.PUBLIC_BASE_URL.rstrip("/") + "/store/app/"
        button = {"type": "default"} if opts["reset"] else {"type": "web_app", "text": "Магазин", "web_app": {"url": url}}
        from django.db.models import Q
        from store.access import OPERATOR_GROUP
        identities = list(TelegramIdentity.objects.select_related("user").filter(
            Q(user__is_superuser=True) | Q(user__groups__name=OPERATOR_GROUP), user__is_active=True).distinct())
        ids = [i.telegram_id for i in identities]
        operators = [i.telegram_id for i in identities if is_store_operator(i.user)]
        client = None if opts["dry_run"] else make_client(timeout=10)
        if client is not None:
            client.METHODS = StoreClient.METHODS | {"setMyCommands"}

        def call(method, label, **payload):
            if client is None:
                self.stdout.write(f"{method} {label} {payload}")
                return
            try:
                client.call(method, **payload)
                self.stdout.write(f"ok {method} {label}")
            except TelegramError as exc:
                self.stderr.write(f"fail {method} {label}: {exc}")

        for tid in ids:
            call("setChatMenuButton", f"chat_id={tid}", chat_id=tid, menu_button=button)
        for tid in operators:
            call("setMyCommands", f"chat_id={tid}", commands=STAFF_COMMANDS, scope={"type": "chat", "chat_id": tid})
        if settings.STORE_BOT_TOKEN and not opts["reset"]:
            # separate store bot: everyone gets the shop button, the buyer commands and the webhook
            from store.webhook import StoreBotClient, store_webhook_secret
            if client is not None:
                client.METHODS = StoreBotClient.METHODS
            call("setChatMenuButton", "default", menu_button=button)
            call("setMyCommands", "default", commands=CUSTOMER_COMMANDS, scope={"type": "default"})
            call("setWebhook", "store", url=settings.PUBLIC_BASE_URL.rstrip("/") + "/store/telegram/webhook/",
                 secret_token=store_webhook_secret(), allowed_updates=["message", "callback_query"], max_connections=1)
        elif StoreSettings.load().public_enabled:
            call("setMyCommands", "default", commands=CUSTOMER_COMMANDS, scope={"type": "default"})
        self.stdout.write(f"Админов: {len(ids)}, операторов: {len(operators)}")
