# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
from django.contrib import admin

from .models import BoardPlayer, BotIdentity, DecidingMap, League, LeagueMatch, LeaguePlayer, LeagueTeam, MatchEvent, RescheduleRequest, Season


class PlayerInline(admin.TabularInline):
    model = LeaguePlayer
    extra = 0


@admin.register(LeagueTeam)
class LeagueTeamAdmin(admin.ModelAdmin):
    list_display = ("name", "league", "captain", "captain_name")
    list_filter = ("league",)
    inlines = [PlayerInline]


@admin.register(LeagueMatch)
class LeagueMatchAdmin(admin.ModelAdmin):
    list_display = ("__str__", "league", "scheduled_at", "status", "score_home", "score_away")
    list_filter = ("league", "status")


admin.site.register([Season, League, MatchEvent, RescheduleRequest, BotIdentity, DecidingMap])


@admin.register(BoardPlayer)
class BoardPlayerAdmin(admin.ModelAdmin):
    """Organizers fix a nick on the roster board here: site_nick wins over the Discord nick."""
    list_display = ("nick", "site_nick", "discord_id", "free_agent", "from_bot")
    search_fields = ("nick", "site_nick", "discord_id")
    fields = ("nick", "site_nick", "discord_id", "free_agent")
    readonly_fields = ("nick", "discord_id")
