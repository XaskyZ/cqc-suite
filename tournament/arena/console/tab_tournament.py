# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
"""Console tab 'tournament' — settings without Django admin."""
from zoneinfo import ZoneInfo

from django import forms
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.db import transaction
from django.shortcuts import redirect
from django.urls import path
from django.utils import timezone
from django.views.decorators.http import require_POST

from ..models import Team, Tournament
from ..services import registration_errors
from .common import console_view, get_tournament, render_tab

DT_FORMAT = "%Y-%m-%dT%H:%M"
FIELDS = ["title", "description", "rules", "prize_pool", "prize_note", "timezone_name", "event_date", "starts_at", "end_registration",
          "checkin_opens_at", "max_teams", "roster_size", "reserve_limit", "reserves_pay", "entry_fee_kzt", "bracket_format", "best_of", "final_best_of", "series_plan",
          "grand_final_reset", "kaspi_url"]


def _dt():
    return forms.DateTimeField(required=False, input_formats=[DT_FORMAT, "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"],
                               widget=forms.DateTimeInput(format=DT_FORMAT, attrs={"type": "datetime-local", "class": "c-input"}))


class TournamentSettingsForm(forms.ModelForm):
    starts_at = _dt()
    end_registration = _dt()
    checkin_opens_at = _dt()

    class Meta:
        model = Tournament
        fields = FIELDS
        labels = {"title": "Название", "description": "Описание", "rules": "Правила", "prize_pool": "Призовой фонд, ₸",
                  "prize_note": "Распределение призов", "event_date": "Дата турнира", "starts_at": "Начало турнира",
                  "end_registration": "Конец регистрации", "checkin_opens_at": "Открытие чек-ина", "max_teams": "Максимум команд",
                  "bracket_format": "Формат сетки", "best_of": "Best of", "final_best_of": "Best of финала",
                  "grand_final_reset": "Повторный гранд-финал", "kaspi_url": "Ссылка Kaspi Pay",
                  "timezone_name": "Часовой пояс (например Asia/Qyzylorda)", "roster_size": "Основных игроков",
                  "reserve_limit": "Максимум запасных", "reserves_pay": "Запасные платят взнос", "entry_fee_kzt": "Взнос с участника, ₸",
                  "series_plan": "BO по раундам (W1=1,W2=3,L1=3,F=5; пусто - общий Best of)"}
        widgets = {
            "title": forms.TextInput(attrs={"class": "c-input"}),
            "description": forms.Textarea(attrs={"class": "c-textarea", "rows": 3}),
            "rules": forms.Textarea(attrs={"class": "c-textarea", "rows": 14}),
            "prize_pool": forms.NumberInput(attrs={"class": "c-input"}),
            "prize_note": forms.Textarea(attrs={"class": "c-textarea", "rows": 2}),
            "event_date": forms.DateInput(format="%Y-%m-%d", attrs={"type": "date", "class": "c-input"}),
            "max_teams": forms.NumberInput(attrs={"class": "c-input"}),
            "bracket_format": forms.Select(attrs={"class": "c-select"}),
            "best_of": forms.NumberInput(attrs={"class": "c-input"}),
            "final_best_of": forms.NumberInput(attrs={"class": "c-input"}),
            "kaspi_url": forms.URLInput(attrs={"class": "c-input"}),
            "entry_fee_kzt": forms.NumberInput(attrs={"class": "c-input"}),
            "series_plan": forms.TextInput(attrs={"class": "c-input"}),
        }


def _zone(t):
    try:
        return ZoneInfo(t.timezone_name) if t.timezone_name else None
    except Exception:
        return None


def _override(t):
    zone = _zone(t)
    return timezone.override(zone) if zone else timezone.override(timezone.get_current_timezone())


def _context(t, form):
    return {"form": form, "t": t, "reg_errors": registration_errors(t),
            "teams_submitted": t.teams.exclude(status=Team.Status.DRAFT).exists()}


@console_view
def index(request):
    t = get_tournament()
    if t is None:
        return render_tab(request, "tournament", "arena/console/tournament.html", {"t": None})
    with _override(t):
        if request.method == "POST":
            form = TournamentSettingsForm(request.POST, instance=t)
            if form.is_valid():
                try:
                    form.save()
                except ValidationError as exc:
                    for message in exc.messages:
                        messages.error(request, message)
                else:
                    messages.success(request, "Настройки турнира сохранены.")
                    return redirect("console_tournament")
            else:
                messages.error(request, "Настройки не сохранены: проверьте поля формы.")
            t = get_tournament()
            ctx = _context(t, form)
        else:
            ctx = _context(t, TournamentSettingsForm(instance=t))
        return render_tab(request, "tournament", "arena/console/tournament.html", ctx)


@console_view
@require_POST
def action(request):
    act = request.POST.get("action")
    try:
        with transaction.atomic():
            t = Tournament.objects.select_for_update().order_by("pk").first()
            if t is None:
                raise ValidationError("Турнир не создан.")
            if act == "open_registration":
                if not t.terms_confirmed:
                    raise ValidationError("Сначала подтвердите условия турнира.")
                t.registration_open = True
                errors = registration_errors(t)
                if errors:
                    raise ValidationError(errors)
                t.save()
                messages.success(request, "Регистрация открыта.")
            elif act == "close_registration":
                t.registration_open = False
                t.save()
                messages.success(request, "Регистрация закрыта.")
            elif act == "confirm_terms":
                if not request.POST.get("confirm"):
                    raise ValidationError("Отметьте подтверждение условий.")
                if not t.rules.strip():
                    raise ValidationError("Нельзя подтвердить условия без правил.")
                t.terms_confirmed = True
                t.save()
                messages.success(request, "Условия подтверждены.")
            elif act == "unconfirm_terms":
                if t.teams.exclude(status=Team.Status.DRAFT).exists():
                    raise ValidationError("Нельзя снять подтверждение: уже есть поданные команды.")
                t.terms_confirmed = False
                t.registration_open = False
                t.save()
                messages.success(request, "Подтверждение условий снято, регистрация закрыта.")
            else:
                raise ValidationError("Неизвестное действие.")
    except ValidationError as exc:
        for message in exc.messages:
            messages.error(request, message)
    return redirect("console_tournament")


urlpatterns = [
    path("", index, name="console_tournament"),
    path("action/", action, name="console_tournament_action"),
]
