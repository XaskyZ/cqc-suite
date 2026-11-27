# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
import json

from django.core.management.base import BaseCommand

from league.lobby_games import apply, record
from league.models import LeagueMatch


class Command(BaseCommand):
    help = "Import a JSONL log of MLBB lobby states ({at, match, lobby, data}) into LobbyGame; the last state per lobby wins."

    def add_arguments(self, parser):
        parser.add_argument("path")

    def handle(self, path, **options):
        last = {}
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                try:
                    entry = json.loads(line)
                    body = entry["data"]
                    if body.get("code") != 0 or not isinstance(body.get("data"), dict):
                        continue
                    last[str(entry["lobby"])] = (int(entry["match"]), body["data"])
                except (ValueError, KeyError, TypeError, AttributeError):
                    continue
        known = set(LeagueMatch.objects.filter(pk__in={m for m, _ in last.values()}).values_list("pk", flat=True))
        saved = 0
        for lobby_id, (match_id, data) in last.items():
            if match_id in known:
                apply(record(match_id, lobby_id), data)
                saved += 1
        self.stdout.write(f"lobbies imported: {saved}")
