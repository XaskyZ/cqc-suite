# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
"""Console tab 'announcements' — broadcasts via site notifications."""
import uuid
from datetime import timedelta

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db.models import Count, Min, Q
from django.http import Http404
from django.shortcuts import redirect
from django.urls import path
from django.utils import timezone

from ..models import Participant, Team
from ..notification_models import Notification
from ..notifications import notify_users, safe_local_path
from .common import console_view, get_tournament, render_tab

PREFIX = "broadcast:"
AUDIENCES = [
    ("captains_submitted", "Капитаны всех отправленных команд (не черновики)"),
    ("captains_confirmed", "Капитаны допущенных команд"),
    ("participants", "Все активные участники с аккаунтами"),
    ("captains_not_checked_in", "Капитаны допущенных команд без чек-ина"),
    ("team", "Одна команда (капитан и участники)"),
    ("staff", "Только организаторы"),
]
AUDIENCE_KEYS = {k for k, _ in AUDIENCES}
SUPERUSER_AUDIENCES = {"participants", "captains_submitted", "captains_confirmed"}
BROADCAST_LIMIT = 5
TEMPLATES = {
    "checkin": ("Чек-ин открыт", "Чек-ин открыт. Подтвердите участие команды на сайте.", "/schedule/", "captains_confirmed"),
    "bracket": ("Сетка опубликована", "Турнирная сетка опубликована. Посмотрите свой первый матч.", "/bracket/", "captains_confirmed"),
    "match15": ("Через 15 минут матч", "Ваш матч начнётся через 15 минут. Подтвердите готовность.", "/schedule/", "participants"),
    "registration": ("Регистрация открыта", "Регистрация команд открыта. Успейте подать заявку.", "/", "captains_submitted"),
}


def resolve_recipients(audience, team_id=None):
    """Return a list of active user ids for the audience."""
    t = get_tournament()
    teams = Team.objects.filter(tournament=t) if t else Team.objects.none()
    users = get_user_model().objects.filter(is_active=True)
    if audience == "captains_submitted":
        ids = teams.exclude(status=Team.Status.DRAFT).values("captain_id")
    elif audience == "captains_confirmed":
        ids = teams.filter(status=Team.Status.CONFIRMED).values("captain_id")
    elif audience == "captains_not_checked_in":
        ids = teams.filter(status=Team.Status.CONFIRMED, checked_in_at__isnull=True).values("captain_id")
    elif audience == "participants":
        ids = Participant.objects.filter(active=True, account_id__isnull=False, team__in=teams).values("account_id")
    elif audience == "team":
        team = teams.filter(pk=team_id).first() if team_id else None
        if not team:
            return []
        extra = Participant.objects.filter(team=team, active=True, account_id__isnull=False).values_list("account_id", flat=True)
        return list(users.filter(Q(pk=team.captain_id) | Q(pk__in=list(extra))).values_list("pk", flat=True))
    elif audience == "staff":
        return list(users.filter(is_staff=True).values_list("pk", flat=True))
    else:
        return []
    return list(users.filter(pk__in=ids).values_list("pk", flat=True))


def _form_data(src):
    return {
        "audience": src.get("audience", "captains_confirmed"),
        "team": str(src.get("team", "")),
        "title": (src.get("title") or "").strip(),
        "body": (src.get("body") or "").strip(),
        "path": (src.get("path") or "/schedule/").strip() or "/schedule/",
    }


def _validate(data):
    errors = []
    if data["audience"] not in AUDIENCE_KEYS:
        errors.append("Выберите аудиторию.")
    if not data["title"] or len(data["title"]) > 180:
        errors.append("Заголовок обязателен, до 180 символов.")
    if len(data["body"]) > 2000:
        errors.append("Текст — до 2000 символов.")
    try:
        safe_local_path(data["path"])
    except ValidationError as exc:
        errors.extend(exc.messages)
    team_id = None
    if data["audience"] == "team":
        if data["team"].isdigit():
            team_id = int(data["team"])
        else:
            errors.append("Выберите команду.")
    return errors, team_id


def _recent_broadcasts(user):
    since = timezone.now() - timedelta(hours=1)
    return (Notification.objects.filter(event_key__startswith=PREFIX, event_key__endswith=f":{user.pk}", created_at__gte=since)
            .values("event_key").distinct().count())


def _teams():
    t = get_tournament()
    return Team.objects.filter(tournament=t).order_by("name") if t else Team.objects.none()


def _history(limit=50):
    rows = (Notification.objects.filter(event_key__startswith=PREFIX).values("event_key")
            .annotate(created=Min("created_at"), title=Min("title"), total=Count("pk"),
                      read=Count("pk", filter=Q(read_at__isnull=False)),
                      sent=Count("pk", filter=Q(sent_at__isnull=False)),
                      stopped=Count("pk", filter=Q(delivery_stopped_at__isnull=False)))
            .order_by("-created")[:limit])
    out = []
    for r in rows:
        r["token"] = r["event_key"][len(PREFIX):].split(":")[0]
        out.append(r)
    return out


@console_view
def index(request):
    ctx = {"audiences": AUDIENCES, "teams": _teams(), "templates": TEMPLATES, "history": _history(), "preview": None}
    if request.method == "POST":
        data = _form_data(request.POST)
        errors, team_id = _validate(data)
        if data["audience"] in SUPERUSER_AUDIENCES and not request.user.is_superuser:
            errors.append("Рассылка всем капитанам и участникам доступна только суперпользователю.")
        action = request.POST.get("action")
        if errors:
            for e in errors:
                messages.error(request, e)
        elif action == "send":
            try:
                token = str(uuid.UUID(request.POST.get("token", "")))
            except ValueError:
                messages.error(request, "Сначала нажмите «Проверить».")
                token = None
            if token:
                key = f"{PREFIX}{token}:{request.user.pk}"
                if Notification.objects.filter(event_key__startswith=f"{PREFIX}{token}").exists():
                    messages.warning(request, "Это объявление уже отправлено.")
                    return redirect("console_announcements_detail", token=token)
                if _recent_broadcasts(request.user) >= BROADCAST_LIMIT:
                    messages.error(request, f"Лимит рассылок: не более {BROADCAST_LIMIT} в час.")
                    return redirect("console_announcements")
                created = notify_users(resolve_recipients(data["audience"], team_id), event_key=key,
                                       title=data["title"], body=data["body"], path=data["path"])
                if not created:
                    messages.warning(request, "Нет получателей — ничего не отправлено.")
                    return redirect("console_announcements")
                messages.success(request, f"Объявление отправлено: {len(created)} получателей.")
                return redirect("console_announcements_detail", token=token)
        else:
            ids = resolve_recipients(data["audience"], team_id)
            users = get_user_model().objects.filter(pk__in=ids).order_by("username")
            ctx["preview"] = {"count": len(ids), "users": list(users[:100]), "token": uuid.uuid4()}
        ctx["form"] = data
    else:
        g = TEMPLATES.get(request.GET.get("tpl", ""))
        ctx["form"] = _form_data({"title": g[0], "body": g[1], "path": g[2], "audience": g[3]} if g else {})
    return render_tab(request, "announcements", "arena/console/announcements.html", ctx)


@console_view
def detail(request, token):
    items = Notification.objects.filter(event_key__startswith=PREFIX + str(token)).select_related("user").order_by("user__username")
    first = items.first()
    if not first:
        raise Http404
    stats = items.aggregate(total=Count("pk"), read=Count("pk", filter=Q(read_at__isnull=False)),
                            sent=Count("pk", filter=Q(sent_at__isnull=False)),
                            stopped=Count("pk", filter=Q(delivery_stopped_at__isnull=False)),
                            tg=Count("pk", filter=Q(telegram_id__isnull=False)))
    return render_tab(request, "announcements", "arena/console/announcements.html",
                      {"detail": {"first": first, "items": items, "stats": stats}})


urlpatterns = [
    path("", index, name="console_announcements"),
    path("<uuid:token>/", detail, name="console_announcements_detail"),
]
