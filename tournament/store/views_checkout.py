# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
"""Checkout: package + account -> confirm -> order -> Kaspi payment page."""
import secrets

from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect
from django.urls import path
from django.utils import timezone

from . import buyer, fulfilment, loyalty, services
from .access import render_store, store_view
from .models import Order, Product, StoreAccount

S = Order.Status


def _lookup_nickname(game_id, zone_id):
    """Best-effort nickname via the site lookup provider; '' when unavailable."""
    try:
        from arena import game_lookup
        if not game_lookup.provider_enabled() or not game_lookup.is_available():
            return ""
        return game_lookup.lookup(game_id, zone_id).nickname
    except Exception:  # noqa: BLE001 - lookup is optional
        return ""


def create_deduped(*, user, client_token, **kwargs):
    """create_order with DB idempotency on (user, client_token). Returns (order, created)."""
    client_token = (client_token or "")[:64]
    if client_token:
        existing = Order.objects.filter(user=user, client_token=client_token).select_related("product").first()
        if existing:
            return existing, False
    try:
        with transaction.atomic():
            order = services.create_order(user=user, **kwargs)
            if client_token:
                Order.objects.filter(pk=order.pk).update(client_token=client_token)
                order.client_token = client_token
    except IntegrityError:
        existing = Order.objects.filter(user=user, client_token=client_token).select_related("product").first()
        if existing:
            return existing, False
        raise
    return order, True


def _prefill(request):
    g = request.GET.get("game_id", "")[:30]
    z = request.GET.get("zone_id", "")[:10]
    try:
        q = int(request.GET.get("quantity", "1"))
    except ValueError:
        q = 1
    return {"game_id": g, "zone_id": z, "quantity": max(1, q)}


def _unavailable(request):
    messages.error(request, "Этот пакет сейчас не продаётся. Выберите другой в каталоге.")
    return redirect("store_home")


def _new_token(request):
    token = secrets.token_urlsafe(16)
    request.session["store_form_tokens"] = request.session.get("store_form_tokens", [])[-9:] + [token]
    return token


def _price_ctx(user, product, qty):
    subtotal = product.price_kzt * qty
    discount, coupon, total = loyalty.preview(user, subtotal)
    return {"subtotal": subtotal, "discount": discount, "total": total,
            "coupon_label": f"Купон −{coupon.percent}%" if coupon else ""}


def _form_ctx(request, product, **extra):
    ctx = {"product": product, "accounts": StoreAccount.objects.filter(user=request.user).order_by("-created_at")[:10],
           "token": _new_token(request), "qty_range": range(1, product.max_qty + 1),
           "bonus_note": buyer.bonus_note(product), "id_help": buyer.ID_HELP, "nick_unchecked": buyer.NICK_UNCHECKED}
    ctx.update(extra)
    try:
        buyer.settle_user(request.user)  # expired orders must not count as "open"
    except ValidationError:
        pass  # another request settled the same order first
    ctx["open_order"] = Order.objects.filter(user=request.user, status=Order.Status.AWAITING_PAYMENT).order_by("-created_at").first()
    return ctx


@store_view
def store_checkout(request):
    code = request.POST.get("product") or request.GET.get("product") or ""
    product = Product.objects.filter(code=code, active=True).first()
    if not product:
        return _unavailable(request)
    if request.method != "POST":
        return render_store(request, "store/checkout.html", _form_ctx(request, product, **_prefill(request)))

    raw_game, raw_zone, raw_qty = request.POST.get("game_id", ""), request.POST.get("zone_id", ""), request.POST.get("quantity", "1")
    save = bool(request.POST.get("save_account"))
    base = dict(quantity=raw_qty, game_id=raw_game, zone_id=raw_zone, save_account=save)
    try:
        qty = int(raw_qty)
    except ValueError:
        qty = 0
    try:
        if not 1 <= qty <= product.max_qty:
            raise ValidationError(f"Количество: от 1 до {product.max_qty}.")
        game_id, zone_id = services.parse_account(raw_game, raw_zone)
    except ValidationError as exc:
        return render_store(request, "store/checkout.html", _form_ctx(request, product, error=" ".join(exc.messages), **base), status=400)
    base.update(quantity=qty, game_id=game_id, zone_id=zone_id)

    if request.POST.get("step") != "create":
        try:
            nickname = fulfilment.verify_account(product, game_id, zone_id) or _lookup_nickname(game_id, zone_id)
        except ValidationError as exc:
            return render_store(request, "store/checkout.html", _form_ctx(request, product, error=" ".join(exc.messages), **base), status=400)
        ctx = _form_ctx(request, product, confirm=True, nickname=nickname, **_price_ctx(request.user, product, qty), **base)
        return render_store(request, "store/checkout.html", ctx)

    # Idempotent create: a form token works exactly once (session) and is deduped in the DB.
    token = request.POST.get("token", "")
    if token:
        dup = Order.objects.filter(user=request.user, client_token=token[:64]).first()
        if dup:
            return redirect("store_order_pay", order_id=dup.id)
    done = request.session.get("store_token_orders", {})
    if token in done:
        return redirect("store_order_pay", order_id=done[token])
    tokens = request.session.get("store_form_tokens", [])
    if not token or token not in tokens:
        messages.error(request, "Форма устарела. Заполните её заново.")
        return redirect(f"{request.path}?product={product.code}")
    try:
        nickname = fulfilment.verify_account(product, game_id, zone_id) or _lookup_nickname(game_id, zone_id)
    except ValidationError as exc:
        return render_store(request, "store/checkout.html", _form_ctx(request, product, error=" ".join(exc.messages), **base), status=400)
    if not request.POST.get("confirmed"):
        ctx = _form_ctx(request, product, confirm=True, error="Подтвердите, что данные верны.",
                        nickname=nickname, **_price_ctx(request.user, product, qty), **base)
        return render_store(request, "store/checkout.html", ctx, status=400)
    tokens.remove(token)
    request.session["store_form_tokens"] = tokens
    try:
        order, _ = create_deduped(user=request.user, client_token=token, product=product, quantity=qty,
                                  game_id=game_id, zone_id=zone_id, nickname=nickname,
                                  channel=Order.Channel.WEB)
    except ValidationError as exc:
        messages.error(request, " ".join(exc.messages))
        return redirect(f"{request.path}?product={product.code}")
    except PermissionDenied:
        raise
    if save:
        StoreAccount.objects.get_or_create(user=request.user, game_id=game_id, zone_id=zone_id,
                                           defaults={"nickname": order.nickname})
    done[token] = str(order.id)
    request.session["store_token_orders"] = dict(list(done.items())[-10:])
    return redirect("store_order_pay", order_id=order.id)


NEUTRAL_DUP = "Номер операции не принят, проверьте его."


def neutral_reference_error(exc):
    text = " ".join(exc.messages)
    return NEUTRAL_DUP if "уже использован" in text else text


def last_rejection_reason(order):
    ev = order.events.filter(action="status", from_status=S.PAYMENT_REVIEW, to_status=S.AWAITING_PAYMENT).exclude(note="").last()
    return ev.note if ev else ""


@store_view
def store_order_pay(request, order_id):
    order = get_object_or_404(Order.objects.select_related("product"), pk=order_id)
    own = order.user_id == request.user.pk
    if not own and not services.is_store_admin(request.user):
        raise Http404
    if request.method == "POST":
        if not own:
            raise PermissionDenied("Оплату может отправить только владелец заказа.")
        try:
            if request.POST.get("action") == "cancel":
                services.transition(order, S.CANCELLED, actor=request.user, role="customer", note="Отменён клиентом")
                messages.success(request, "Заказ отменён.")
            else:
                if order.status == S.AWAITING_PAYMENT and order.expires_at and timezone.now() >= order.expires_at:
                    services.expire_overdue()
                    raise ValidationError("Время на оплату истекло. Создайте новый заказ.")
                services.transition(order, S.PAYMENT_REVIEW, actor=request.user, role="customer",
                                    payment_reference=request.POST.get("payment_reference", ""))
                messages.success(request, "Оплата на проверке: оператор найдёт её в Kaspi по сумме и времени.")
        except ValidationError as exc:
            messages.error(request, neutral_reference_error(exc))
        return redirect("store_order_pay", order_id=order.id)
    order = buyer.settle_expiry(order)  # overdue -> expired; the order page then offers the late-payment form
    if order.status != S.AWAITING_PAYMENT:
        return redirect("store_order_detail", order_id=order.id)
    remaining = max(0, int((order.expires_at - timezone.now()).total_seconds())) if order.expires_at else 0
    return render_store(request, "store/pay.html", {
        "order": order, "remaining_seconds": remaining, "own": own, "can_pay": own, "reject_reason": last_rejection_reason(order),
        "pay_steps": buyer.pay_steps(order.amount_kzt), "bonus_note": buyer.bonus_note(order.product),
    })


urlpatterns = [
    path("buy/", store_checkout, name="store_checkout"),
    path("order/<uuid:order_id>/pay/", store_order_pay, name="store_order_pay"),
]
