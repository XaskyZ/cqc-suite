# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
"""Telegram Mini App. The page shell is public and shows nothing sensitive; data comes from JSON
endpoints authenticated by Telegram WebApp initData (header X-Telegram-Init-Data)."""
import hashlib
import hmac
import json
import time
from functools import wraps
from urllib.parse import parse_qs, parse_qsl

from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import JsonResponse
from django.shortcuts import render
from django.urls import path
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt

from . import buyer, loyalty
from .models import Order, Product, StoreAccount, StoreSettings
from .services import can_access_store, create_order, transition

MAX_AGE = 3600
MAX_OPEN_AWAITING = 3
NEUTRAL_DUP = "Номер операции не принят, проверьте его."


def validate_init_data(init_data, token, now=None):
    """Return the Telegram user dict if initData is authentic and fresh, else None."""
    if not init_data or not token or len(init_data) > 4096:
        return None
    try:
        pairs = dict(parse_qsl(init_data, keep_blank_values=True, strict_parsing=True))
    except ValueError:
        return None
    received = pairs.pop("hash", "")
    check = "\n".join(f"{k}={v}" for k, v in sorted(pairs.items()))
    secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    expected = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    if not received or not hmac.compare_digest(expected, received):
        return None
    now = now or time.time()
    try:
        auth_date = int(pairs.get("auth_date", ""))
        user = json.loads(pairs.get("user", ""))
        int(user["id"])
    except (ValueError, KeyError, TypeError):
        return None
    if now - auth_date > MAX_AGE or auth_date - now > 300:
        return None
    return user


def _err(message, status, code=""):
    return JsonResponse({"ok": False, "error": message, "code": code}, status=status)


def _limited(request, scope, limit, seconds):
    from arena import rate_limits
    ok, retry = rate_limits.consume(f"tg-user-{request.store_user.pk}", f"store-{scope}", limit, seconds)
    if ok:
        return None
    return _err("Слишком много запросов. Попробуйте позже.", 429, "rate_limited")


def api(func):
    @csrf_exempt
    @wraps(func)
    def wrapped(request, *args, **kwargs):
        from arena.models import TelegramIdentity
        init = request.headers.get("X-Telegram-Init-Data", "")
        tg = validate_init_data(init, settings.STORE_BOT_TOKEN) or validate_init_data(init, settings.TELEGRAM_BOT_TOKEN)
        if not tg and not init:
            return _err("Откройте магазин через Telegram.", 401, "no_telegram")
        if not tg:
            return _err("Не удалось подтвердить Telegram-сессию.", 401, "session")
        user, created = loyalty.ensure_user(tg)
        if not user.is_active:
            return _err("Аккаунт заблокирован.", 403, "not_linked")
        start = ""
        try:
            start = str(parse_qs(init).get("start_param", [""])[0])
        except Exception:
            pass
        if created and start.startswith(loyalty.REF_PREFIX):
            loyalty.attach_referral(user, start, True)
        if not can_access_store(user):
            return _err("Магазин пока закрыт.", 403, "closed")
        request.store_user = user
        response = func(request, *args, **kwargs)
        response["Cache-Control"] = "no-store"
        return response
    return wrapped


def _body(request):
    try:
        data = json.loads(request.body or b"{}")
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def _order(o, cfg=None):
    cfg = cfg or StoreSettings.load()
    return {"id": str(o.id), "code": o.code, "status": o.status, "status_label": o.get_status_display(),
            "product": o.summary if len(o.lines()) > 1 else o.product.display_title, "quantity": o.quantity, "amount": o.amount_kzt,
            "discount": o.discount_kzt, "wallet": o.wallet_kzt,
            "game_id": o.game_id, "zone_id": o.zone_id, "nickname": o.nickname,
            "expires_at": o.expires_at.isoformat() if o.expires_at else None,
            "created_at": o.created_at.isoformat(), "bonus_note": buyer.bonus_note(o.product),
            "next": buyer.next_step(o, cfg), "pay_steps": buyer.pay_steps(o.amount_kzt)}


def index(request):
    return render(request, "store/miniapp.html")


@api
def session(request):
    u = request.store_user
    conf = StoreSettings.load()
    c = loyalty.best_coupon(u)
    spent, nxt, pct = loyalty.next_tier(u)
    count, earned = loyalty.referrals(u)
    bot = getattr(settings, "STORE_BOT_USERNAME", "") or "cqcstore_bot"
    accounts = [{"id": a.pk, "game_id": a.game_id, "zone_id": a.zone_id, "nickname": a.nickname}
                for a in StoreAccount.objects.filter(user=u).order_by("-pk")[:10]]
    return JsonResponse({"ok": True, "user": {"name": u.get_full_name() or u.get_username()},
                         "wallet": loyalty.balance(u),
                         "coupon": {"percent": c.percent, "label": loyalty.coupon_label(c)} if c else None,
                         "referral": {"link": f"https://t.me/{bot.lstrip('@')}?start={loyalty.ref_code(u)}", "count": count, "earned": earned},
                         "tier": {"spent": spent, "next": nxt, "percent": pct}, "accounts": accounts,
                         "kaspi_url": conf.kaspi_url, "support": conf.support_contact, "reviews_url": conf.reviews_url,
                         "coupons": [{"percent": x.percent, "label": loyalty.coupon_label(x)} for x in loyalty.coupons(u)],
                         "history": [{"kind": e.get_kind_display(), "amount": e.amount_kzt, "note": e.note, "at": e.created_at.isoformat()}
                                     for e in u.wallet_entries.all()[:15]],
                         "tiers": [{"amount": a, "percent": pc} for a, pc in loyalty.parse_tiers(conf.tiers)],
                         "eta": conf.delivery_eta_text, "refund": conf.refund_policy,
                         "id_help": buyer.ID_HELP, "nick_unchecked": buyer.NICK_UNCHECKED})


@api
def league(request):
    u = request.store_user
    place, spent = loyalty.place_of(u)
    prizes = loyalty.prizes()
    top = [{"place": i, "name": loyalty.display_name(user, hidden), "spent": amount, "prize": prizes.get(i), "me": user.pk == u.pk}
           for i, (user, amount, hidden) in enumerate(loyalty.leaderboard(), 1)]
    ladder = []
    prev = 0
    for limit, name in loyalty.RANKS:
        ladder.append({"name": name, "range": f"{prev + 1}–{limit}" if limit else f"{prev + 1}+"})
        prev = limit or prev
    return JsonResponse({"ok": True, "season": timezone.localtime().strftime("%Y-%m"), "place": place, "spent": spent,
                         "rank": loyalty.rank_for(place), "top": top, "ladder": ladder, "prizes_enabled": bool(prizes)})


@api
def account_delete(request):
    if request.method != "POST":
        return _err("Только POST.", 405)
    pk = _body(request).get("id")
    if not isinstance(pk, int) or isinstance(pk, bool):
        return _err("Аккаунт не найден.", 404)
    deleted, _ = StoreAccount.objects.filter(pk=pk, user=request.store_user).delete()
    if not deleted:
        return _err("Аккаунт не найден.", 404)
    return JsonResponse({"ok": True})


@api
def catalog(request):
    items = [{"id": p.pk, "code": p.code, "kind": p.kind, "title": p.display_title, "base": p.base,
              "bonus": p.bonus, "price": p.price_kzt, "max_qty": p.max_qty, "tag": p.tag, "detail": p.detail,
              "bonus_note": buyer.bonus_note(p)}
             for p in Product.objects.filter(active=True)]
    return JsonResponse({"ok": True, "products": items})


@api
def orders(request):
    buyer.settle_user(request.store_user)
    qs = Order.objects.filter(user=request.store_user).select_related("product")[:30]
    cfg = StoreSettings.load()
    return JsonResponse({"ok": True, "orders": [_order(o, cfg) for o in qs]})


@api
def order_create(request):
    if request.method != "POST":
        return _err("Только POST.", 405)
    from .views_checkout import create_deduped
    data = _body(request)
    token = str(data.get("client_token", ""))[:64]
    if token:
        dup = Order.objects.filter(user=request.store_user, client_token=token).select_related("product").first()
        if dup:
            return JsonResponse({"ok": True, "order": _order(dup), "kaspi_url": StoreSettings.load().kaspi_url})
    limited = _limited(request, "create", 10, 600)
    if limited:
        return limited
    buyer.settle_user(request.store_user)  # overdue orders must not count against the open-order cap
    if Order.objects.filter(user=request.store_user, status=Order.Status.AWAITING_PAYMENT).count() >= MAX_OPEN_AWAITING:
        return _err(f"Уже есть {MAX_OPEN_AWAITING} неоплаченных заказа. Оплатите или отмените их.", 400, "too_many_open")
    raw = data.get("items")
    if raw is None:
        raw = [{"id": data.get("product"), "qty": data.get("quantity", 1)}]
    if not isinstance(raw, list) or not raw:
        return _err("Корзина пуста.", 400)
    items = []
    for it in raw:
        pid = it.get("id") if isinstance(it, dict) else None
        qty = it.get("qty", 1) if isinstance(it, dict) else 1
        product = Product.objects.filter(pk=pid).first() if isinstance(pid, int) and not isinstance(pid, bool) else None
        if not product:
            return _err("Пакет не найден.", 400)
        if not isinstance(qty, int) or isinstance(qty, bool):
            return _err("Неверное количество.", 400)
        items.append((product, qty))
    nickname = ""
    try:
        from . import fulfilment
        from .services import parse_account
        gid, zid = parse_account(str(data.get("game_id", "")), str(data.get("zone_id", "")))
        nickname = fulfilment.verify_account(items[0][0], gid, zid)
    except ValidationError as exc:
        text = " ".join(exc.messages)
        return _err(text, 400, "account_not_found" if "не найден" in text else "")
    try:
        order, created = create_deduped(user=request.store_user, client_token=token, items=items, nickname=nickname,
                                        game_id=str(data.get("game_id", "")), zone_id=str(data.get("zone_id", "")),
                                        channel=Order.Channel.MINIAPP, use_wallet=bool(data.get("use_wallet")))
    except ValidationError as exc:
        return _err(" ".join(exc.messages), 400)
    except PermissionDenied:
        return _err("Магазин пока закрыт.", 403, "closed")
    if created:
        StoreAccount.objects.update_or_create(user=request.store_user, game_id=order.game_id, zone_id=order.zone_id,
                                              defaults={"nickname": order.nickname})
    order = Order.objects.select_related("product").get(pk=order.pk)
    return JsonResponse({"ok": True, "order": _order(order), "kaspi_url": StoreSettings.load().kaspi_url},
                        status=201 if created else 200)


@api
def order_reorder(request):
    if request.method != "POST":
        return _err("Только POST.", 405)
    order = Order.objects.select_related("product").filter(pk=str(_body(request).get("order_id", "")), user=request.store_user).first()         if _valid_uuid(_body(request).get("order_id")) else None
    if not order:
        return _err("Заказ не найден.", 404)
    return JsonResponse({"ok": True, "items": [{"id": p.pk, "qty": q, "active": p.active} for p, q in order.lines()],
                         "account": {"game_id": order.game_id, "zone_id": order.zone_id, "nickname": order.nickname}})


def _valid_uuid(v):
    import uuid
    try:
        uuid.UUID(str(v))
        return True
    except ValueError:
        return False


@api
def account_check(request):
    """Recipient check before the confirmation screen: nickname ('' when it cannot be verified) or an error."""
    if request.method != "POST":
        return _err("Только POST.", 405)
    limited = _limited(request, "check", 30, 600)
    if limited:
        return limited
    data = _body(request)
    pid = data.get("product")
    product = Product.objects.filter(pk=pid, active=True).first() if isinstance(pid, int) else None
    if not product:
        return _err("Этот пакет сейчас не продаётся.", 400, "product_unavailable")
    try:
        from . import fulfilment
        from .services import parse_account
        gid, zid = parse_account(str(data.get("game_id", "")), str(data.get("zone_id", "")))
        nickname = fulfilment.verify_account(product, gid, zid)
    except ValidationError as exc:
        text = " ".join(exc.messages)
        return _err(text, 400, "account_not_found" if "не найден" in text else "")
    return JsonResponse({"ok": True, "game_id": gid, "zone_id": zid, "nickname": nickname or ""})


@api
def order_pay(request, order_id):
    if request.method != "POST":
        return _err("Только POST.", 405)
    order = Order.objects.filter(pk=order_id, user=request.store_user).first()
    if not order:
        return _err("Заказ не найден.", 404)
    limited = _limited(request, "pay", 20, 3600)
    if limited:
        return limited
    try:
        order = transition(order, Order.Status.PAYMENT_REVIEW, actor=request.store_user, role="customer",
                           payment_reference=str(_body(request).get("reference", "")))
    except ValidationError as exc:
        text = " ".join(exc.messages)
        return _err(NEUTRAL_DUP if "уже использован" in text else text, 400)
    return JsonResponse({"ok": True, "order": _order(order)})


@api
def order_detail(request, order_id):
    order = Order.objects.select_related("product").filter(pk=order_id, user=request.store_user).first()
    if not order:
        return _err("Заказ не найден.", 404)
    order = buyer.settle_expiry(order)
    events = []
    for e in order.events.all():
        if e.action not in ("created", "status"):
            continue
        note = e.note if e.to_status in ("awaiting", "cancelled", "refunded") and e.action == "status" else ""
        events.append({"status": e.to_status, "label": Order.Status(e.to_status).label, "at": e.created_at.isoformat(), "note": note})
    data = _order(order)
    data["events"] = events
    return JsonResponse({"ok": True, "order": data, "kaspi_url": StoreSettings.load().kaspi_url})


@api
def order_cancel(request, order_id):
    if request.method != "POST":
        return _err("Только POST.", 405)
    order = Order.objects.filter(pk=order_id, user=request.store_user).first()
    if not order:
        return _err("Заказ не найден.", 404)
    try:
        order = transition(order, Order.Status.CANCELLED, actor=request.store_user, role="customer", note="Отменено клиентом")
    except ValidationError as exc:
        return _err(" ".join(exc.messages), 400)
    return JsonResponse({"ok": True, "order": _order(order)})


urlpatterns = [
    path("app/", index, name="store_miniapp"),
    path("app/api/session/", session, name="store_miniapp_session"),
    path("app/api/catalog/", catalog, name="store_miniapp_catalog"),
    path("app/api/league/", league, name="store_miniapp_league"),
    path("app/api/accounts/delete/", account_delete, name="store_miniapp_account_delete"),
    path("app/api/orders/", orders, name="store_miniapp_orders"),
    path("app/api/check/", account_check, name="store_miniapp_check"),
    path("app/api/order/", order_create, name="store_miniapp_order"),
    path("app/api/reorder/", order_reorder, name="store_miniapp_reorder"),
    path("app/api/order/<uuid:order_id>/", order_detail, name="store_miniapp_order_detail"),
    path("app/api/order/<uuid:order_id>/cancel/", order_cancel, name="store_miniapp_cancel"),
    path("app/api/order/<uuid:order_id>/pay/", order_pay, name="store_miniapp_pay"),
]
