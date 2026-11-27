# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
"""Console tab 'overview' — match-day mission control."""
from django.db.models import Count, Sum
from django.urls import path, reverse
from django.utils import timezone

from ..models import GameAccountDispute, Match, MatchReport, Participant, Payment, Team
from ..services import registration_errors
from .common import console_view, get_tournament, render_tab


def countdown(moment, now):
    if not moment:
        return "не задано"
    seconds = int((moment - now).total_seconds())
    if seconds <= 0:
        return "прошло"
    days, rest = divmod(seconds, 86400)
    hours, rest = divmod(rest, 3600)
    minutes = rest // 60
    if days:
        return f"через {days} д {hours} ч"
    if hours:
        return f"через {hours} ч {minutes} мин"
    return f"через {minutes} мин"


def lifecycle(t, now, has_matches, all_done):
    steps = ["Черновик", "Регистрация", "Чек-ин", "Сетка", "Игры", "Завершён"]
    if all_done:
        idx = 5
    elif has_matches and t.starts_at and now >= t.starts_at:
        idx = 4
    elif has_matches:
        idx = 3
    elif t.checkin_opens_at and now >= t.checkin_opens_at:
        idx = 2
    elif t.registration_open:
        idx = 1
    else:
        idx = 0
    percent = round(idx / (len(steps) - 1) * 10) * 10
    return {
        "steps": [{"title": s, "done": i <= idx, "current": i == idx} for i, s in enumerate(steps)],
        "percent": percent, "current": steps[idx],
    }


@console_view
def index(request):
    t = get_tournament()
    now = timezone.now()
    ctx = {"now": now}
    if t is None:
        return render_tab(request, "overview", "arena/console/overview.html", ctx)
    teams = {r["status"]: r["n"] for r in t.teams.values("status").annotate(n=Count("pk"))}
    pending = teams.get(Team.Status.PENDING, 0)
    checked_in = t.teams.filter(status=Team.Status.CONFIRMED, checked_in_at__isnull=False).count()
    players = Participant.objects.filter(tournament=t, active=True).count()
    pay = Payment.objects.filter(participant__tournament=t, participant__active=True)
    in_review = pay.filter(status=Payment.Status.REVIEW).count()
    paid_sum = pay.filter(status=Payment.Status.CONFIRMED, required=True).aggregate(s=Sum("amount"))["s"] or 0
    real = t.matches.filter(active=True).exclude(resolution__in=[Match.Resolution.BYE, Match.Resolution.EMPTY])
    total = real.count()
    played = real.filter(completed_at__isnull=False).count()
    reports = MatchReport.objects.filter(match__tournament=t, status=MatchReport.Status.PENDING).count()
    disputes = GameAccountDispute.objects.filter(status=GameAccountDispute.Status.PENDING).count()
    checkin_open = bool(t.checkin_opens_at and now >= t.checkin_opens_at)
    not_checked = t.teams.filter(status=Team.Status.CONFIRMED, checked_in_at__isnull=True).count() if checkin_open else 0

    attention = []
    if in_review:
        attention.append({"text": f"Оплат на проверке: {in_review}", "url": reverse("console_payments")})
    if pending:
        attention.append({"text": f"Команд ожидает проверки: {pending}", "url": reverse("console_teams")})
    if reports:
        attention.append({"text": f"Обращений по матчам: {reports}", "url": reverse("console_matches") + "#reports"})
    if disputes:
        attention.append({"text": f"Споров по игровым аккаунтам: {disputes}", "url": reverse("console_players")})
    if not_checked:
        attention.append({"text": f"Допущено, но без чек-ина: {not_checked}", "url": reverse("console_teams")})
    if t.registration_open:
        for err in registration_errors(t):
            attention.append({"text": err, "url": reverse("console_tournament")})

    upcoming = list(real.filter(completed_at__isnull=True).select_related("team_a", "team_b").order_by("scheduled_at", "round", "index")[:5])
    last = list(real.filter(completed_at__isnull=False).select_related("team_a", "team_b", "winner").order_by("-completed_at")[:5])
    ctx.update({
        "t": t,
        "teams": {"draft": teams.get("draft", 0), "pending": pending, "confirmed": teams.get("confirmed", 0), "rejected": teams.get("rejected", 0)},
        "checked_in": checked_in, "players": players, "in_review": in_review, "paid_sum": paid_sum,
        "played": played, "total": total, "reports": reports, "disputes": disputes,
        "attention": attention, "upcoming": upcoming, "last": last,
        "timeline": [{"title": n, "at": v, "left": countdown(v, now)} for n, v in
                     [("Конец регистрации", t.end_registration), ("Открытие чек-ина", t.checkin_opens_at), ("Старт турнира", t.starts_at)]],
        "life": lifecycle(t, now, t.matches.exists(), bool(total) and played == total),
    })
    return render_tab(request, "overview", "arena/console/overview.html", ctx)


urlpatterns = [path("", index, name="console_overview")]
