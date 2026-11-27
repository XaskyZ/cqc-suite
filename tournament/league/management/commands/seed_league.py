# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
from django.core.management.base import BaseCommand
from django.db import transaction

from league import identity
from league.models import League, LeaguePlayer, LeagueTeam, Season
from league.seed_data import SEASON, TEAMS


class Command(BaseCommand):
    help = "Create Season 1 with leagues S/A/B and the approved rosters (idempotent: existing teams are kept)."

    @transaction.atomic
    def handle(self, *args, **options):
        season, _ = Season.objects.get_or_create(name=SEASON, defaults={"is_active": True})
        for tier in ("S", "A", "B"):
            League.objects.get_or_create(season=season, tier=tier)
        created = 0
        for tier, teams in TEAMS.items():
            league = League.objects.get(season=season, tier=tier)
            for name, emoji, captain_discord, captain_name, players in teams:
                team, is_new = LeagueTeam.objects.get_or_create(
                    league=league, name=name,
                    defaults={"emoji": emoji, "captain_discord_id": captain_discord, "captain_name": captain_name})
                if not is_new:
                    continue
                created += 1
                for order, (role, nick, discord_id, stars) in enumerate(players):
                    LeaguePlayer.objects.create(team=team, role=role, nickname=nick, discord_id=discord_id or "",
                                                stars=stars, order=order)
        linked = identity.link_all()
        self.stdout.write(f"teams created: {created}, accounts linked: {linked}")
