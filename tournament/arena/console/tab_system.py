# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
"""Console tab 'system' — health and maintenance (no secrets are ever rendered)."""
import json
import platform
import time
from io import StringIO
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import django
from django.conf import settings
from django.contrib import messages
from django.contrib.sessions.models import Session
from django.core.management import call_command
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.db.models import Min, Q
from django.shortcuts import redirect
from django.urls import path
from django.utils import timezone
from django.views.decorators.http import require_POST

from ..models import Outbox, RateLimitBucket
from ..notification_models import Notification
from .common import console_view, get_tournament, render_tab


def _db_info():
    info = {"vendor": connection.vendor, "name": connection.settings_dict.get("ENGINE", "").rsplit(".", 1)[-1]}
    try:
        started = time.perf_counter()
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
        info["latency_ms"] = round((time.perf_counter() - started) * 1000, 2)
    except Exception:
        info["latency_ms"] = None
    return info


def _unapplied():
    try:
        executor = MigrationExecutor(connection)
        plan = executor.migration_plan(executor.loader.graph.leaf_nodes())
        return [f"{m.app_label}.{m.name}" for m, _ in plan]
    except Exception:
        return None


def _age(moment, now):
    if not moment:
        return "—"
    seconds = max(0, int((now - moment).total_seconds()))
    if seconds < 60:
        return f"{seconds} с"
    if seconds < 3600:
        return f"{seconds // 60} мин"
    if seconds < 86400:
        return f"{seconds // 3600} ч {seconds % 3600 // 60} мин"
    return f"{seconds // 86400} д"


def _webhook_marker():
    marker = settings.BASE_DIR / ".local" / "cloud-webhook.json"
    try:
        if not marker.exists():
            return None
        host = urlsplit(json.loads(marker.read_text(encoding="utf-8")).get("url", "")).hostname
        return host or "есть"
    except Exception:
        return "есть"


def _tournament_tz(t):
    try:
        return ZoneInfo(getattr(t, "timezone_name", "") or settings.TIME_ZONE)
    except Exception:
        return timezone.get_current_timezone()


@console_view
def index(request):
    now = timezone.now()
    t = get_tournament()
    tz = _tournament_tz(t)
    outbox = Outbox.objects.filter(sent_at__isnull=True)
    failed = outbox.filter(attempts__gt=0).exclude(last_error="").count()
    notes = Notification.objects.filter(telegram_id__isnull=False)
    stopped = notes.filter(delivery_stopped_at__isnull=False).count()
    sent = notes.filter(sent_at__isnull=False).count()
    pending_notes = notes.filter(sent_at__isnull=True, delivery_stopped_at__isnull=True).count()
    unapplied = _unapplied()
    config = [
        ("ALLOWED_HOSTS", ", ".join(settings.ALLOWED_HOSTS) or "—"),
        ("CSRF_TRUSTED_ORIGINS", ", ".join(settings.CSRF_TRUSTED_ORIGINS) or "—"),
        ("PUBLIC_BASE_URL", settings.PUBLIC_BASE_URL),
        ("TIME_ZONE", settings.TIME_ZONE),
        ("EVENT_TELEGRAM_ENABLED", settings.EVENT_TELEGRAM_ENABLED),
        ("DEBUG", settings.DEBUG),
    ]
    return render_tab(request, "system", "arena/console/system.html", {
        "demo_mode": settings.DEMO_MODE,
        "db": _db_info(),
        "unapplied": unapplied,
        "outbox_pending": outbox.count(),
        "outbox_failed": failed,
        "outbox_oldest": _age(outbox.aggregate(m=Min("created_at"))["m"], now),
        "notes_pending": pending_notes, "notes_sent": sent, "notes_stopped": stopped,
        "telegram_configured": bool(settings.TELEGRAM_BOT_TOKEN),
        "webhook": _webhook_marker(),
        "rate_limits": RateLimitBucket.objects.count(),
        "rate_limits_expired": RateLimitBucket.objects.filter(expires_at__lte=now).count(),
        "sessions": Session.objects.count(),
        "django_version": django.get_version(),
        "python_version": platform.python_version(),
        "server_time": now.strftime("%d.%m.%Y %H:%M:%S UTC"),
        "tz_time": now.astimezone(tz).strftime("%d.%m.%Y %H:%M:%S"),
        "tz_name": str(tz),
        "config": config,
        "is_superuser": request.user.is_superuser,
    })


@console_view(superuser=True)
@require_POST
def deliver_outbox(request):
    from ..telegram import deliver_pending_outbox
    before = Outbox.objects.filter(sent_at__isnull=True).count()
    deliver_pending_outbox()
    after = Outbox.objects.filter(sent_at__isnull=True).count()
    messages.success(request, f"Очередь кассира обработана: было {before}, осталось {after}.")
    return redirect("console_system")


@console_view(superuser=True)
@require_POST
def purge_limits(request):
    out = StringIO()
    call_command("purge_rate_limits", stdout=out)
    messages.success(request, out.getvalue().strip() or "Лимиты очищены.")
    return redirect("console_system")


@console_view(superuser=True)
@require_POST
def clear_sessions(request):
    call_command("clearsessions")
    messages.success(request, "Истёкшие сессии удалены.")
    return redirect("console_system")


urlpatterns = [
    path("", index, name="console_system"),
    path("deliver-outbox/", deliver_outbox, name="console_system_deliver_outbox"),
    path("purge-limits/", purge_limits, name="console_system_purge_limits"),
    path("clear-sessions/", clear_sessions, name="console_system_clear_sessions"),
]
