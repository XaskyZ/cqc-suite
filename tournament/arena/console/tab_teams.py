# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
"""Console tab 'teams': filters, row/bulk actions, CSV export, team detail."""
import csv

from django.contrib import messages
from django.contrib.admin.models import CHANGE, LogEntry
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect
from django.urls import path
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from .. import checkin, services
from ..models import Team
from .common import console_view, get_tournament, render_tab

PER_PAGE = 25
SORTS = {"created": ("-created_at", "pk"), "name": ("name", "pk"), "status": ("status", "name")}


def csv_cell(value):
    text = "" if value is None else str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


def teams_queryset(tournament):
    active = Q(participants__active=True)
    required_unpaid = active & Q(participants__payment__required=True) & ~Q(participants__payment__status="confirmed")
    return Team.objects.filter(tournament=tournament).select_related("captain", "captain__telegram_identity").annotate(
        main_count=Count("participants", filter=active & Q(participants__is_reserve=False), distinct=True),
        reserve_count=Count("participants", filter=active & Q(participants__is_reserve=True), distinct=True),
        paid_count=Count("participants", filter=active & Q(participants__payment__status="confirmed"), distinct=True),
        unpaid_count=Count("participants", filter=required_unpaid, distinct=True),
    )


def filtered(request, tournament):
    qs = teams_queryset(tournament)
    g = request.GET
    if g.get("status", "") in Team.Status.values:
        qs = qs.filter(status=g["status"])
    if g.get("checkin") == "yes":
        qs = qs.filter(checked_in_at__isnull=False)
    elif g.get("checkin") == "no":
        qs = qs.filter(checked_in_at__isnull=True)
    if g.get("payment") == "complete":
        qs = qs.filter(unpaid_count=0, main_count__gt=0)
    elif g.get("payment") == "incomplete":
        qs = qs.filter(Q(unpaid_count__gt=0) | Q(main_count=0))
    q = g.get("q", "").strip()
    if q:
        qs = qs.filter(Q(name__icontains=q) | Q(captain__username__icontains=q)
                       | Q(captain__telegram_identity__username__icontains=q.lstrip("@")))
    return qs.order_by(*SORTS.get(g.get("sort"), SORTS["created"]))


def _back(request):
    target = request.POST.get("next", "")
    if target.startswith("/console/") and url_has_allowed_host_and_scheme(target, allowed_hosts={request.get_host()}):
        return redirect(target)
    return redirect("console_teams")


def reject_team(team_id, actor, reason):
    reason = (reason or "").strip()
    with transaction.atomic():
        team = Team.objects.select_for_update().get(pk=team_id)
        if not reason or len(reason) > 1000:
            raise ValidationError("Укажите причину отклонения (до 1000 символов).")
        if team.tournament.matches.exists():
            raise ValidationError("После формирования сетки отклонить команду нельзя.")
        team.status = Team.Status.REJECTED
        team.rejection_reason = reason
        team.save(update_fields=["status", "rejection_reason"])
        services.notify_team_status(team, "Заявка команды отклонена", reason)
        LogEntry.objects.log_actions(user_id=actor.pk, queryset=Team.objects.filter(pk=team.pk), action_flag=CHANGE,
                                     change_message="Отклонение команды: " + reason)


def run_action(action, team, user, reason=""):
    if action == "confirm":
        services.confirm_team(team, user)
    elif action == "reject":
        reject_team(team.pk, user, reason)
    elif action == "reopen":
        services.reopen_team(team, user, reason)
    elif action == "roster":
        services.check_roster(team, user)
    elif action == "checkin":
        checkin.check_in(team, user)
    elif action == "undo_checkin":
        checkin.undo_check_in(team, user)
    else:
        raise ValidationError("Неизвестное действие.")


LABELS = {"confirm": "допущена", "reject": "отклонена", "reopen": "возвращена на сбор состава",
          "roster": "состав проверен", "checkin": "чек-ин отмечен", "undo_checkin": "чек-ин отменён"}


@console_view
def index(request):
    tournament = get_tournament()
    qs = filtered(request, tournament)
    if request.GET.get("export") == "csv":
        return export_csv(qs)
    page = Paginator(qs, PER_PAGE).get_page(request.GET.get("page"))
    params = request.GET.copy()
    params.pop("page", None)
    return render_tab(request, "teams", "arena/console/teams.html", {
        "page": page, "teams": page.object_list, "statuses": Team.Status.choices, "f": request.GET,
        "query": params.urlencode(), "next": request.get_full_path(), "total": qs.count(),
    })


@require_POST
@console_view
def action(request, team_id):
    team = get_object_or_404(Team, pk=team_id, tournament=get_tournament())
    act = request.POST.get("action", "")
    try:
        run_action(act, team, request.user, request.POST.get("reason", ""))
        messages.success(request, f"{team.name}: {LABELS[act]}.")
    except ValidationError as exc:
        for m in exc.messages:
            messages.error(request, f"{team.name}: {m}")
    return _back(request)


@require_POST
@console_view
def bulk(request):
    ids = [int(i) for i in request.POST.getlist("ids") if i.isdigit()]
    act = request.POST.get("action", "")
    teams = list(Team.objects.filter(pk__in=ids, tournament=get_tournament()).select_related("captain").order_by("created_at", "pk"))
    if not teams:
        messages.error(request, "Выберите хотя бы одну команду.")
        return _back(request)
    if act == "export":
        return export_csv(teams)
    if act not in ("confirm", "checkin"):
        messages.error(request, "Неизвестное массовое действие.")
        return _back(request)
    done = 0
    for team in teams:
        try:
            run_action(act, team, request.user)
            done += 1
        except ValidationError as exc:
            for m in exc.messages:
                messages.error(request, f"{team.name}: {m}")
    if done:
        messages.success(request, f"Выполнено для команд: {done}.")
    return _back(request)


def export_csv(teams):
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = 'attachment; filename="cqc-teams.csv"'
    response.write("﻿")
    writer = csv.writer(response, delimiter=";")
    writer.writerow(["Команда", "Статус", "Чек-ин", "Капитан", "Контакт", "Игрок", "Game ID", "Server ID", "Запасной"])
    for team in teams:
        players = list(team.participants.filter(active=True).order_by("is_reserve", "pk")) or [None]
        for p in players:
            writer.writerow([csv_cell(v) for v in (
                team.name, team.get_status_display(),
                team.checked_in_at.strftime("%d.%m %H:%M") if team.checked_in_at else "",
                team.captain.username if team.captain_id else "", team.contact,
                p.nickname if p else "", p.game_id if p else "", p.server_id if p else "",
                ("да" if p.is_reserve else "") if p else "")])
    return response


@console_view
def detail(request, team_id):
    team = get_object_or_404(teams_queryset(get_tournament()), pk=team_id)
    players = team.participants.select_related("payment").order_by("-active", "is_reserve", "pk")
    journal = LogEntry.objects.filter(content_type=ContentType.objects.get_for_model(Team), object_id=str(team.pk)
                                      ).select_related("user").order_by("-action_time")[:50]
    from ..team_removal import blockers
    return render_tab(request, "teams", "arena/console/teams.html", {
        "team": team, "players": players, "journal": journal, "next": request.get_full_path(), "detail": True,
        "delete_blockers": blockers(team) if request.user.is_superuser else None,
    }, title=f"Команда: {team.name}")


@require_POST
@console_view(superuser=True)
def delete(request, team_id):
    from django.core.exceptions import PermissionDenied

    from ..team_removal import delete_team
    team = get_object_or_404(Team, pk=team_id, tournament=get_tournament())
    try:
        name = delete_team(team.pk, request.user, request.POST.get("reason", ""), force=request.POST.get("force") == "on")
    except (ValidationError, PermissionDenied) as exc:
        for m in (exc.messages if isinstance(exc, ValidationError) else [str(exc) or "Недостаточно прав."]):
            messages.error(request, m)
        return redirect("console_teams_detail", team_id=team.pk)
    messages.success(request, f"Команда «{name}» удалена. Копия данных сохранена в журнале (раздел «Журнал»).")
    return redirect("console_teams")


urlpatterns = [
    path("", index, name="console_teams"),
    path("bulk/", bulk, name="console_teams_bulk"),
    path("<int:team_id>/", detail, name="console_teams_detail"),
    path("<int:team_id>/action/", action, name="console_teams_action"),
    path("<int:team_id>/delete/", delete, name="console_teams_delete"),
]
