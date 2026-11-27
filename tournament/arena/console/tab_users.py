# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
"""Console tab 'users' — user list, detail and role management."""
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Exists, OuterRef, Q
from django.shortcuts import get_object_or_404, redirect
from django.urls import path
from django.views.decorators.http import require_POST

from ..models import Participant, Team
from ..notification_models import Notification
from ..rule_models import RulesAcceptance
from .common import console_view, render_tab

PER_PAGE = 30
FILTERS = ["staff", "superuser", "active", "telegram", "captain", "participant"]


def _users(params):
    User = get_user_model()
    qs = User.objects.select_related("telegram_identity").annotate(
        is_captain=Exists(Team.objects.filter(captain=OuterRef("pk"))),
        is_participant=Exists(Participant.objects.filter(account=OuterRef("pk"), active=True)),
        team_count=Count("teams", distinct=True),
    )
    q = (params.get("q") or "").strip()
    if q:
        qs = qs.filter(Q(username__icontains=q) | Q(telegram_identity__username__icontains=q.lstrip("@"))
                       | Q(telegram_identity__first_name__icontains=q))
    flt = {"staff": Q(is_staff=True), "superuser": Q(is_superuser=True), "active": Q(is_active=True),
           "telegram": Q(telegram_identity__isnull=False), "captain": Q(is_captain=True),
           "participant": Q(is_participant=True)}
    for key, cond in flt.items():
        val = params.get(key)
        if val == "1":
            qs = qs.filter(cond)
        elif val == "0":
            qs = qs.exclude(cond)
    return qs.order_by("-date_joined", "-pk")


def _acceptances(target):
    from ..rules import rules_version
    current, rows = {}, []
    for a in RulesAcceptance.objects.filter(user=target).select_related("tournament").order_by("-accepted_at"):
        if a.tournament_id not in current:
            current[a.tournament_id] = rules_version(a.tournament)
        a.is_current = a.version == current[a.tournament_id]
        a.short = a.version[:8]
        rows.append(a)
    return rows


@console_view
def index(request):
    qs = _users(request.GET)
    page = Paginator(qs, PER_PAGE).get_page(request.GET.get("page"))
    keep = request.GET.copy()
    keep.pop("page", None)
    return render_tab(request, "users", "arena/console/users.html",
                      {"page": page, "filters": [{"name": f, "value": request.GET.get(f, "")} for f in FILTERS], "query": keep.urlencode(), "get": request.GET})


@console_view
def detail(request, user_id):
    target = get_object_or_404(get_user_model().objects.select_related("telegram_identity"), pk=user_id)
    ctx = {
        "target": target,
        "teams": Team.objects.filter(captain=target).order_by("-created_at"),
        "participations": Participant.objects.filter(account=target).select_related("team").order_by("-created_at"),
        "notifications_count": Notification.objects.filter(user=target).count(),
        "acceptances": _acceptances(target),
        "is_self": target.pk == request.user.pk, "is_store_operator": target.groups.filter(name="store_operator").exists(), "is_match_manager": target.groups.filter(name="match_manager").exists(),
    }
    return render_tab(request, "users", "arena/console/users.html", ctx)


def _refuse(request, target, text):
    messages.error(request, text)
    return redirect("console_users_detail", user_id=target.pk)


@console_view(superuser=True)
@require_POST
def action(request, user_id):
    User = get_user_model()
    op = request.POST.get("op")
    with transaction.atomic():
        target = get_object_or_404(User.objects.select_for_update(), pk=user_id)
        if op not in {"grant_staff", "revoke_staff", "deactivate", "activate", "grant_super", "revoke_super", "grant_store", "revoke_store", "grant_matches", "revoke_matches"}:
            return _refuse(request, target, "Неизвестное действие.")
        if target.pk == request.user.pk:
            return _refuse(request, target, "Нельзя менять собственные права и статус.")
        if target.is_superuser and not request.user.is_superuser:
            return _refuse(request, target, "Суперпользователя может менять только суперпользователь.")
        if target.is_superuser and op in {"revoke_staff", "deactivate", "revoke_super"}:
            others = User.objects.filter(is_superuser=True, is_active=True).exclude(pk=target.pk).exists()
            if not others:
                return _refuse(request, target, "Нельзя отключить последнего суперпользователя.")
        if op in {"grant_matches", "revoke_matches"}:
            from ..roles import manager_group
            from django.contrib.admin.models import CHANGE, LogEntry
            from django.contrib.contenttypes.models import ContentType
            if op == "grant_matches":
                target.groups.add(manager_group())
                text = "Выдан доступ менеджера матчей: счёт, техпоражения, старт, лобби, обращения."
            else:
                target.groups.remove(manager_group())
                text = "Доступ менеджера матчей снят."
            LogEntry.objects.create(user_id=request.user.pk, content_type=ContentType.objects.get_for_model(User), object_id=str(target.pk),
                                    object_repr=str(target)[:200], action_flag=CHANGE, change_message=text)
            messages.success(request, text)
            return redirect("console_users_detail", user_id=target.pk)
        if op in {"grant_store", "revoke_store"}:
            # Only the store_operator group: it never touches is_staff (store operators are not tournament
            # organizers). This view is superuser-only, and a superuser runs the shop without the group.
            from django.contrib.admin.models import CHANGE, LogEntry
            from django.contrib.contenttypes.models import ContentType
            from store.access import operator_group
            group = operator_group()
            if op == "grant_store":
                target.groups.add(group)
                text = "Выдан доступ к управлению магазином (группа store_operator)."
            else:
                target.groups.remove(group)
                text = "Доступ к управлению магазином снят (группа store_operator)."
            LogEntry.objects.create(user_id=request.user.pk, content_type=ContentType.objects.get_for_model(User), object_id=str(target.pk),
                                    object_repr=str(target)[:200], action_flag=CHANGE, change_message=text)
            messages.success(request, text)
            return redirect("console_users_detail", user_id=target.pk)
        if op == "grant_super":
            target.is_staff = target.is_superuser = True
            fields, text = ["is_staff", "is_superuser"], "Полные права владельца выданы."
        elif op == "revoke_super":
            target.is_superuser = False
            fields, text = ["is_superuser"], "Права владельца сняты, остался организатором."
        elif op == "grant_staff":
            target.is_staff = True
            fields, text = ["is_staff"], "Права организатора выданы."
        elif op == "revoke_staff":
            target.is_staff = False
            fields, text = ["is_staff"], "Права организатора сняты."
        elif op == "deactivate":
            target.is_active = False
            fields, text = ["is_active"], "Аккаунт отключён."
        else:
            target.is_active = True
            fields, text = ["is_active"], "Аккаунт включён."
        target.save(update_fields=fields)
    messages.success(request, text)
    return redirect("console_users_detail", user_id=target.pk)


urlpatterns = [
    path("", index, name="console_users"),
    path("<int:user_id>/", detail, name="console_users_detail"),
    path("<int:user_id>/action/", action, name="console_users_action"),
]
