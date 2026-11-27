# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
import csv

from django.contrib import admin
from django.http import HttpResponse
from django.urls import reverse
from django.utils.html import format_html
from .forms import TournamentAdminForm
from .models import DiscordIdentity, GameAccount, Match, Outbox, Participant, Payment, PaymentAudit, Team, TelegramIdentity, Tournament
from .rule_models import RulesAcceptance

admin.site.site_header = 'CQC · Настройки турнира'
admin.site.site_title = 'Организатор CQC'
admin.site.index_title = 'Управление турниром'


class ReadOnlyAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def get_readonly_fields(self, request, obj=None):
        return [field.name for field in self.model._meta.fields]


@admin.register(RulesAcceptance)
class RulesAcceptanceAdmin(ReadOnlyAdmin):
    list_display = ('user', 'tournament', 'version', 'accepted_at')
    search_fields = ('user__username', 'version')


@admin.register(Tournament)
class TournamentAdmin(admin.ModelAdmin):
    form = TournamentAdminForm
    list_display = ('title', 'event_date', 'registration_open', 'terms_confirmed')
    readonly_fields = ('created_at',)
    fieldsets = (
        ('Общие сведения', {'fields': ('title', 'game', 'description', 'rules')}),
        ('Сроки и часовой пояс', {'fields': ('timezone_name', 'event_date', 'starts_at', 'end_registration', 'checkin_opens_at')}),
        ('Состав и взносы', {'fields': ('max_teams', 'roster_size', 'reserve_limit', 'reserves_pay', 'entry_fee_kzt', 'series_plan', 'kaspi_url'), 'description': 'Взнос берётся с каждого оплачивающего участника. Сначала согласуйте условия запасных.'}),
        ('Сетка и призы', {'fields': ('bracket_format', 'best_of', 'final_best_of', 'grand_final_reset', 'prize_pool', 'prize_note'), 'description': 'Double Elimination — верхняя и нижняя сетки с гранд-финалом; Single Elimination — до одного поражения, без матча за 3-е место (повторный финал не используется). BO3 означает до двух побед. Пары первого раунда определяются случайной жеребьёвкой среди допущенных команд (при включённом чек-ине — среди прошедших его).'}),
        ('Запуск регистрации', {'fields': ('terms_confirmed', 'registration_open', 'created_at')}),
    )

    def has_add_permission(self, request):
        return not Tournament.objects.exists() and super().has_add_permission(request)

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Team)
class TeamAdmin(ReadOnlyAdmin):
    list_display = ('name', 'captain', 'status', 'checked_in_at', 'roster_checked_at')
    list_filter = ('status',)
    search_fields = ('name', 'captain__username')
    actions = ('export_csv',)

    @admin.action(description='Выгрузить выбранные команды в CSV')
    def export_csv(self, request, queryset):
        def cell(value):
            text = '' if value is None else str(value)
            return "'" + text if text[:1] in ('=', '+', '-', '@', '\t', '\r') else text
        response = HttpResponse(content_type='text/csv; charset=utf-8')
        response['Content-Disposition'] = 'attachment; filename="cqc-teams.csv"'
        response.write('\ufeff')
        writer = csv.writer(response, delimiter=';')
        writer.writerow(['Команда', 'Статус', 'Чек-ин', 'Капитан', 'Контакт', 'Игрок', 'Game ID', 'Server ID', 'Запасной'])
        teams = queryset.select_related('captain').prefetch_related('participants').order_by('created_at', 'pk')
        for team in teams:
            players = [player for player in team.participants.all() if player.active] or [None]
            for player in players:
                writer.writerow([cell(v) for v in (
                    team.name, team.get_status_display(), team.checked_in_at.strftime('%d.%m %H:%M') if team.checked_in_at else '',
                    team.captain.username if team.captain_id else '', team.contact,
                    player.nickname if player else '', player.game_id if player else '', player.server_id if player else '',
                    ('да' if player.is_reserve else '') if player else '')])
        return response


@admin.register(Participant)
class ParticipantAdmin(ReadOnlyAdmin):
    list_display = ('nickname', 'team', 'account', 'is_reserve', 'registration_confirmed')
    list_filter = ('registration_confirmed', 'is_reserve')
    search_fields = ('nickname', 'team__name', 'game_id')


@admin.register(Payment)
class PaymentAdmin(ReadOnlyAdmin):
    list_display = ('participant', 'amount', 'status', 'reviewed_at', 'reviewed_by', 'reviewed_by_telegram', 'review_link')
    list_filter = ('status', 'required')
    search_fields = ('participant__nickname', 'participant__team__name', 'bank_reference')

    @admin.display(description='Проверка')
    def review_link(self, obj):
        return format_html('<a href="{}">Проверить взнос</a>', reverse('review_payment', args=[obj.pk])) if obj.status == 'review' else '—'


@admin.register(PaymentAudit)
class AuditAdmin(ReadOnlyAdmin):
    list_display = ('payment', 'from_status', 'to_status', 'actor_user', 'actor_telegram', 'created_at')
    list_filter = ('to_status',)


@admin.register(Match)
class MatchAdmin(ReadOnlyAdmin):
    list_display = ('key', 'bracket', 'team_a', 'team_b', 'scheduled_at', 'winner', 'edit_link')
    list_filter = ('bracket',)

    @admin.display(description='Управление')
    def edit_link(self, obj):
        return format_html('<a href="{}">Расписание и результат</a>', reverse('match_edit', args=[obj.pk]))


@admin.register(Outbox)
class OutboxAdmin(ReadOnlyAdmin):
    list_display = ('payment', 'kind', 'created_at', 'sent_at', 'attempts', 'last_error')


@admin.register(TelegramIdentity)
class TelegramIdentityAdmin(ReadOnlyAdmin):
    list_display = ('user', 'telegram_id', 'username', 'linked_at')
    search_fields = ('user__username', 'username', 'telegram_id')


@admin.register(DiscordIdentity)
class DiscordIdentityAdmin(ReadOnlyAdmin):
    list_display = ('user', 'discord_id', 'username', 'global_name', 'linked_at')
    search_fields = ('user__username', 'username', 'global_name', 'discord_id')


@admin.register(GameAccount)
class GameAccountAdmin(ReadOnlyAdmin):
    list_display = ('user', 'nickname', 'game_id', 'server_id', 'lookup_provider', 'lookup_checked_at')
    search_fields = ('nickname', 'game_id', 'server_id')
