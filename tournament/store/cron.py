"""Minute tick for the store, called by the VPS crontab (Vercel has no per-minute scheduler on this plan).

POST /store/cron/tick/ with header X-CQC-Cron: store_cron_secret(). Idempotent: reminders are journaled
(OrderEvent action "reminded") and expiry goes through services.transition.
"""
import hashlib
import hmac
import logging
from datetime import timedelta

from django.conf import settings
from django.http import JsonResponse
from django.urls import path
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from arena.models import TelegramIdentity

from . import loyalty, notify, services
from .bot_texts import t
from .models import Order, OrderEvent

logger = logging.getLogger(__name__)
S = Order.Status
REMIND_MINUTES = 5


def store_cron_secret():
    if settings.STORE_CRON_SECRET:
        return settings.STORE_CRON_SECRET
    key = settings.STORE_BOT_TOKEN or settings.SECRET_KEY
    return hmac.new(key.encode(), b"cqc-store-cron", hashlib.sha256).hexdigest()[:48]


def remind_unpaid(now=None, client=None):
    """One reminder per order, a few minutes before an unpaid order expires."""
    now = now or timezone.now()
    due = (Order.objects.filter(status=S.AWAITING_PAYMENT, expires_at__gt=now, expires_at__lte=now + timedelta(minutes=REMIND_MINUTES),
                                user__isnull=False).exclude(events__action="reminded"))
    sent = 0
    for order in due[:50]:
        OrderEvent.objects.create(order=order, action="reminded", from_status=order.status, to_status=order.status)
        identity = TelegramIdentity.objects.filter(user_id=order.user_id).first()
        if not identity or not notify._enabled():
            continue
        lang = loyalty.profile(order.user).lang
        minutes = max(1, int((order.expires_at - now).total_seconds() // 60))
        client = client or notify.make_client()
        markup = [[{"text": t(lang, "btn_paid"), "callback_data": f"sh:pd:{order.pk.hex}"}],
                  [{"text": t(lang, "btn_cancel_order"), "callback_data": f"sh:cx:{order.pk.hex}"}]]
        notify._send(client, identity.telegram_id, t(lang, "reminder", code=order.code, minutes=minutes), markup)
        sent += 1
    return sent


def tournament_tick():
    """Tournament event notifications: readiness reminders are queued on the site; Telegram delivery runs only
    when EVENT_TELEGRAM_ENABLED is on (send_pending_notifications checks it)."""
    from arena.notifications import queue_readiness_reminders, send_pending_notifications
    queued = queue_readiness_reminders()
    sent = send_pending_notifications(limit=20)
    return {"queued": queued, "sent": sent.get("sent", 0), "delivery_disabled": bool(sent.get("disabled"))}


def _part(name, func):
    """Each part of the tick is isolated: a failure in one never stops the others."""
    try:
        return func()
    except Exception:  # noqa: BLE001
        logger.warning("cron tick part %s failed", name, exc_info=True)
        return "failed"


def tick(now=None):
    def league():
        from league import notify as league_notify, services as league_services
        return {"confirmed": league_services.auto_confirm(now), "forfeits": league_services.auto_forfeit(now),
                "reminders": league_notify.reminders(now)}
    result = {"league": _part("league", league)}
    def roster():
        from league.board import sync_league
        return sync_league()  # правки доски на сайте → команды лиги
    result["roster"] = _part("roster", roster)

    def lobbies():
        from league.lobby_games import refresh
        return refresh(now)
    result["lobbies"] = _part("lobbies", lobbies)
    result["reminded"] = _part("reminded", lambda: remind_unpaid(now))
    result["expired"] = _part("expired", lambda: services.expire_overdue(now))
    result["stale"] = _part("stale", notify.stale_orders_alert)
    result["tournament"] = _part("tournament", tournament_tick)
    return result


@csrf_exempt
@require_POST
def tick_view(request):
    supplied = request.headers.get("X-CQC-Cron", "")
    if not supplied or not hmac.compare_digest(supplied.encode(), store_cron_secret().encode()):
        return JsonResponse({"ok": False}, status=403)
    try:
        result = tick()
    except Exception:  # noqa: BLE001 - the crontab only needs to know it failed
        logger.warning("store cron tick failed", exc_info=True)
        return JsonResponse({"ok": False}, status=500)
    return JsonResponse({"ok": True, **result})


urlpatterns = [path("cron/tick/", tick_view, name="store_cron_tick")]
