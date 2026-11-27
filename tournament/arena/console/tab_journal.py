# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
"""Console tab 'journal' — unified read-only audit trail."""
import csv
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.conf import settings
from django.contrib.admin.models import CHANGE, LogEntry
from django.contrib.contenttypes.models import ContentType
from django.db.models import Q
from django.http import HttpResponse
from django.urls import path, reverse
from django.utils import timezone

from ..models import GameAccountDispute, MatchAudit, MatchReport, Participant, PaymentAudit, Team, Tournament
from ..rule_models import RulesAcceptance
from .common import console_view, get_tournament, render_tab

PAGE = 50
CSV_CAP = 5000
TYPES = [
    ("payment", "Платежи"), ("match", "Матчи"), ("team", "Команды"), ("dispute", "Споры аккаунтов"),
    ("report", "Обращения по матчам"), ("rules", "Правила"), ("checkin", "Чек-ин"), ("withdrawal", "Снятия игроков"),
]
BADGES = {"payment": "info", "match": "warn", "team": "info", "dispute": "bad", "report": "warn",
          "rules": "good", "checkin": "good", "withdrawal": "bad"}
TYPE_TITLES = dict(TYPES)


def _tz(t):
    for name in (getattr(t, "timezone_name", ""), settings.TIME_ZONE):
        try:
            if name:
                return ZoneInfo(name)
        except Exception:
            continue
    return timezone.get_current_timezone()


def _name(user):
    return (user.get_full_name() or user.username) if user else ""


def _short(value, n=140):
    text = " ".join(str(value).split())
    return text if len(text) <= n else text[: n - 1] + "…"


def _diff(before, after):
    before, after = before or {}, after or {}
    parts = []
    for key in dict.fromkeys(list(before) + list(after)):
        if before.get(key) != after.get(key):
            parts.append(f"{key}: {_short(before.get(key, '—'), 30)} → {_short(after.get(key, '—'), 30)}")
    return "; ".join(parts[:6])


def _sources():
    """(type, queryset factory, time field, actor lookup, search fields, builder)."""

    def payment(a):
        who = _name(a.actor_user) or (f"Telegram {a.actor_telegram}" if a.actor_telegram else "система")
        text = f"{a.from_status} → {a.to_status}" + (f" · {a.bank_reference}" if a.bank_reference else "")
        if a.reason:
            text += f" · {a.reason}"
        return who, f"Платёж #{a.payment_id}", reverse("review_payment", args=[a.payment_id]), text

    def match(a):
        text = f"{a.action}: {_diff(a.before, a.after) or 'без изменений'}" + (f" · {a.reason}" if a.reason else "")
        return _name(a.actor), f"Матч #{a.match_id}", reverse("match_edit", args=[a.match_id]), text

    def team(e):
        if e.content_type_id != ct.pk:
            return _name(e.user), "Турнир", reverse("console_tournament"), e.change_message
        return _name(e.user), f"Команда #{e.object_id}", reverse("console_teams_detail", args=[e.object_id]), e.change_message

    def dispute(d):
        return (_name(d.reviewed_by), f"Спор {d.game_id} ({d.server_id})", reverse("account_dispute_review", args=[d.pk]),
                f"{d.get_status_display()}: {d.decision_reason}")

    def report(r):
        return (_name(r.reviewed_by), f"Обращение #{r.pk} · матч #{r.match_id}", reverse("match_edit", args=[r.match_id]) + "#reports",
                f"{r.get_status_display()}: {r.decision_reason}")

    def rules(r):
        return _name(r.user), "Правила", reverse("rules"), f"Принята версия {r.version}"

    def checkin(t):
        return _name(t.checked_in_by), f"Команда {t.name}", reverse("console_teams_detail", args=[t.pk]), "Чек-ин команды"

    def withdrawal(p):
        return (_name(p.withdrawn_by), f"{p.nickname} ({p.team.name})", reverse("console_teams_detail", args=[p.team_id]),
                f"Игрок снят: {p.withdrawal_reason}")

    ct = ContentType.objects.get_for_model(Team)
    tournament_ct = ContentType.objects.get_for_model(Tournament)
    return [
        ("payment", lambda: PaymentAudit.objects.select_related("actor_user"), "created_at", "actor_user__username",
         ["reason", "bank_reference", "payment_id"], payment),
        ("match", lambda: MatchAudit.objects.select_related("actor"), "created_at", "actor__username",
         ["action", "reason"], match),
        ("team", lambda: LogEntry.objects.filter(content_type__in=[ct, tournament_ct], action_flag=CHANGE).select_related("user"),
         "action_time", "user__username", ["change_message"], team),
        ("dispute", lambda: GameAccountDispute.objects.filter(reviewed_at__isnull=False).select_related("reviewed_by"),
         "reviewed_at", "reviewed_by__username", ["decision_reason", "game_id", "nickname"], dispute),
        ("report", lambda: MatchReport.objects.filter(reviewed_at__isnull=False).select_related("reviewed_by"),
         "reviewed_at", "reviewed_by__username", ["decision_reason", "message"], report),
        ("rules", lambda: RulesAcceptance.objects.select_related("user"), "accepted_at", "user__username",
         ["version"], rules),
        ("checkin", lambda: Team.objects.filter(checked_in_at__isnull=False).select_related("checked_in_by"),
         "checked_in_at", "checked_in_by__username", ["name"], checkin),
        ("withdrawal", lambda: Participant.objects.filter(withdrawn_at__isnull=False).select_related("withdrawn_by", "team"),
         "withdrawn_at", "withdrawn_by__username", ["withdrawal_reason", "nickname", "team__name"], withdrawal),
    ]


def _parse_date(value):
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return None


def build_timeline(params, tz, limit):
    """Return (entries, total). Fetches at most `limit` rows per source."""
    kind = params.get("type") or ""
    actor = (params.get("actor") or "").strip()
    q = (params.get("q") or "").strip()
    d_from, d_to = _parse_date(params.get("date_from")), _parse_date(params.get("date_to"))
    entries, total = [], 0
    for key, factory, tfield, afield, sfields, builder in _sources():
        if kind and kind != key:
            continue
        qs = factory()
        if actor:
            qs = qs.filter(**{f"{afield}__icontains": actor})
        if d_from:
            qs = qs.filter(**{f"{tfield}__gte": datetime.combine(d_from, time.min, tzinfo=tz)})
        if d_to:
            qs = qs.filter(**{f"{tfield}__lt": datetime.combine(d_to + timedelta(days=1), time.min, tzinfo=tz)})
        if q:
            cond = Q()
            for f in sfields:
                if f.endswith("_id"):
                    if q.lstrip("#").isdigit():
                        cond |= Q(**{f: int(q.lstrip("#"))})
                else:
                    cond |= Q(**{f"{f}__icontains": q})
            qs = qs.filter(cond)
        total += qs.count()
        for obj in qs.order_by(f"-{tfield}", "-pk")[:limit]:
            who, label, url, summary = builder(obj)
            entries.append({"time": getattr(obj, tfield).astimezone(tz), "type": key, "type_title": TYPE_TITLES[key],
                            "badge": BADGES[key], "actor": who or "—", "object": label, "url": url,
                            "summary": _short(summary, 400)})
    entries.sort(key=lambda e: e["time"], reverse=True)
    return entries, total


def _cell(value):
    value = str(value)
    return "'" + value if value[:1] in "=+-@\t\r" else value


@console_view
def index(request):
    tz = _tz(get_tournament())
    params = request.GET
    try:
        page = max(1, int(params.get("page", 1)))
    except ValueError:
        page = 1
    if params.get("export") == "csv":
        entries, _ = build_timeline(params, tz, CSV_CAP)
        response = HttpResponse(content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = 'attachment; filename="journal.csv"'
        response.write("﻿")
        w = csv.writer(response)
        w.writerow(["Время", "Тип", "Кто", "Объект", "Описание"])
        for e in entries:
            w.writerow([e["time"].strftime("%Y-%m-%d %H:%M:%S"), e["type_title"], _cell(e["actor"]),
                        _cell(e["object"]), _cell(e["summary"])])
        return response
    entries, total = build_timeline(params, tz, page * PAGE)
    shown = entries[(page - 1) * PAGE: page * PAGE]
    query = params.copy()
    query.pop("page", None)
    query.pop("export", None)
    qs = query.urlencode()
    return render_tab(request, "journal", "arena/console/journal.html", {
        "entries": shown, "total": total, "page": page, "types": TYPES, "f": params,
        "has_prev": page > 1, "has_next": total > page * PAGE,
        "base_qs": qs + "&" if qs else "", "export_qs": (qs + "&" if qs else "") + "export=csv",
        "tz_name": str(tz),
    })


urlpatterns = [path("", index, name="console_journal")]
