# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
"""Customer shop inside Telegram (store bot @cqcstore_bot, and the shop part of the tournament bot).

One message is edited in place (menu -> catalog -> checkout ...). Server-side session per Telegram user in
BotState `shop:<tg id>`: cart, the account being bought for, wallet toggle and what free text we expect
(the Game ID or the Kaspi receipt number), so buyers just type - no reply-to needed.

Entry point `handle(update, client) -> bool` (False = not ours, pass on). Callback prefix `sh:`.
Commands: /start (store bot only, payload `shop` / `ref_<id>`), /diamonds, /myorders, /shop_menu.
Buyers get a Telegram-only account on first contact (loyalty.ensure_user); no site login needed.
"""
import json
import logging
import uuid
from html import escape
from urllib.parse import quote

from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.utils import timezone

from arena import rate_limits
from arena.models import BotState, TelegramIdentity
from arena.telegram import TelegramError

from . import buyer, fulfilment, loyalty, services, stickers
from .bot_texts import t
from .models import Order, Product, StoreAccount, StoreSettings

logger = logging.getLogger(__name__)
S = Order.Status
KINDS = (Product.Kind.PASS, Product.Kind.BONUS, Product.Kind.DIAMONDS)
KIND_KEYS = {Product.Kind.DIAMONDS: "kind_diamonds", Product.Kind.BONUS: "kind_bonus", Product.Kind.PASS: "kind_passes"}
STATUS_ICON = {S.AWAITING_PAYMENT: "⏳", S.PAYMENT_REVIEW: "🔎", S.PAID: "💸", S.PURCHASING: "🛒", S.DELIVERED: "✅",
               S.CANCELLED: "✖", S.EXPIRED: "⌛", S.REFUNDED: "↩️", S.FAILED: "⚠️"}
ACTIVE = {S.AWAITING_PAYMENT, S.PAYMENT_REVIEW, S.PAID, S.PURCHASING}
COMMANDS = {"/diamonds", "/myorders", "/shop_menu"}
SESSION_PREFIX = "shop:"


# ---- telegram helpers -------------------------------------------------------------------------

def _base():
    return settings.PUBLIC_BASE_URL.rstrip("/")


def _call(client, method, **payload):
    try:
        return client.call(method, **payload)
    except TelegramError:
        logger.warning("store shop %s failed", method)
        return None


def _send(client, chat, text, markup=None):
    payload = {"chat_id": chat, "text": text[:4000], "parse_mode": "HTML", "disable_web_page_preview": True}
    if markup is not None:
        payload["reply_markup"] = {"inline_keyboard": markup}
    return _call(client, "sendMessage", **payload)


def _show(client, query, text, markup=None):
    """Edit the callback's message in place; fall back to a new message."""
    m = (query or {}).get("message") or {}
    chat, mid = (m.get("chat") or {}).get("id"), m.get("message_id")
    if chat and mid:
        try:
            client.call("editMessageText", chat_id=chat, message_id=mid, text=text[:4000], parse_mode="HTML",
                        disable_web_page_preview=True, reply_markup={"inline_keyboard": markup or []})
            return
        except TelegramError as exc:
            if "not modified" in str(exc).lower():
                return
            logger.warning("store shop edit failed")
    _send(client, chat or query["from"]["id"], text, markup)


def _render(client, ctx, text, markup):
    if ctx.query:
        _show(client, ctx.query, text, markup)
    else:
        _send(client, ctx.chat, text, markup)


def _answer(client, query, text="", alert=False):
    if query and query.get("id"):
        _call(client, "answerCallbackQuery", callback_query_id=query["id"], text=text[:200], show_alert=alert)


def _btn(text, data):
    return {"text": text, "callback_data": data}


# ---- session ------------------------------------------------------------------------------------

def _load(tg_id):
    row = BotState.objects.filter(key=f"{SESSION_PREFIX}{tg_id}").first()
    try:
        data = json.loads(row.value) if row else {}
    except ValueError:
        data = {}
    data.setdefault("cart", {})
    return data


def _save(tg_id, data):
    BotState.objects.update_or_create(key=f"{SESSION_PREFIX}{tg_id}", defaults={"value": json.dumps(data)})


class Ctx:
    def __init__(self, user, tg_id, chat, query=None, lang="ru"):
        self.user, self.tg_id, self.chat, self.query, self.lang = user, tg_id, chat, query, lang
        self.session = _load(tg_id)

    def t(self, key, **kw):
        return t(self.lang, key, **kw)

    def save(self):
        _save(self.tg_id, self.session)


def _ctx(tg, chat, query=None, create=True):
    """(Ctx, created) or (None, False) when the user is unknown and create=False."""
    if create:
        user, created = loyalty.ensure_user(tg)
    else:
        identity = TelegramIdentity.objects.select_related("user").filter(telegram_id=int(tg["id"])).first()
        if not identity:
            return None, False
        user, created = identity.user, False
    lang = loyalty.profile(user).lang
    return Ctx(user, int(tg["id"]), chat, query, lang), created


# ---- screens -----------------------------------------------------------------------------------

def _menu_markup(ctx):
    cfg = StoreSettings.load()
    rows = [[_btn(ctx.t("btn_buy"), "sh:cat")],
            [{"text": ctx.t("btn_app"), "web_app": {"url": f"{_base()}/store/app/"}}],
            [_btn(ctx.t("btn_orders"), "sh:my"), _btn(ctx.t("btn_profile"), "sh:pr")],
            [_btn(ctx.t("btn_wallet"), "sh:wl"), _btn(ctx.t("btn_bonus"), "sh:bn")],
            [_btn(ctx.t("btn_top"), "sh:top"), _support_button(ctx, cfg)]]
    extra = [_btn(ctx.t("btn_about"), "sh:ab")]
    if cfg.reviews_url:
        extra.insert(0, {"text": ctx.t("btn_reviews"), "url": cfg.reviews_url})
    rows.append(extra)
    rows.append([_btn(ctx.t("btn_lang"), "sh:lang")])
    return rows


def _support_url(cfg, text=""):
    contact = (cfg.support_contact or "").strip()
    if contact.startswith("@"):
        url = f"https://t.me/{contact[1:]}"
    elif contact.startswith(("https://", "http://")):
        url = contact
    else:
        return None
    if text and "t.me/" in url and "?" not in url:
        url += "?text=" + quote(text)
    return url


def _support_button(ctx, cfg):
    url = _support_url(cfg)
    return {"text": ctx.t("btn_support"), "url": url} if url else _btn(ctx.t("btn_support"), "sh:sup")


def menu(client, ctx):
    lines = [ctx.t("welcome")]
    bal = loyalty.balance(ctx.user)
    if bal:
        lines.append(ctx.t("balance_line", balance=bal))
    coupon = loyalty.best_coupon(ctx.user)
    if coupon:
        lines.append(ctx.t("coupon_line", percent=coupon.percent))
    _render(client, ctx, "\n\n".join(lines), _menu_markup(ctx))


def _cart_lines(ctx):
    """[(product, qty)] from the session, dropping packages that stopped selling."""
    cart = ctx.session.get("cart") or {}
    products = {str(p.pk): p for p in Product.objects.filter(pk__in=[int(k) for k in cart if k.isdigit()], active=True)}
    return [(products[k], q) for k, q in cart.items() if k in products and q > 0]


def _cart_text(ctx, lines=None):
    lines = _cart_lines(ctx) if lines is None else lines
    if not lines:
        return ctx.t("cart_empty")
    return ctx.t("cart_line", items=escape(", ".join(f"{_name(p)} ×{q}" for p, q in lines)))


def _total(lines):
    return sum(p.price_kzt * q for p, q in lines)


def _label(product):
    if product.kind == Product.Kind.PASS:
        return product.display_title
    return f"{product.base}+{product.bonus}" if product.bonus else f"{product.base}"


def _name(product):
    return product.display_title if product.kind == Product.Kind.PASS else f"{_label(product)} 💎"


def catalog(client, ctx):
    products = list(Product.objects.filter(active=True))
    if not products:
        return _render(client, ctx, ctx.t("catalog_empty"), [[_btn(ctx.t("btn_menu"), "sh:home")]])
    cart = ctx.session.get("cart") or {}
    rows = []
    for kind in KINDS:
        items = [p for p in products if p.kind == kind]
        if not items:
            continue
        rows.append([_btn(ctx.t(KIND_KEYS[kind]), "sh:noop")])
        per_row = 1 if kind == Product.Kind.PASS else 2
        for i in range(0, len(items), per_row):
            row = []
            for p in items[i:i + per_row]:
                qty = cart.get(str(p.pk), 0)
                badge = f" (×{qty})" if qty else ""
                row.append(_btn(f"{'✅ ' if qty else ''}{_label(p)} · {p.price_kzt}₸{badge}", f"sh:a:{p.pk}"))
            rows.append(row)
    lines = _cart_lines(ctx)
    if lines:
        rows.append([_btn(ctx.t("btn_reset"), "sh:rs"), _btn(ctx.t("btn_edit_cart"), "sh:ct")])
        rows.append([_btn(ctx.t("btn_checkout", total=_total(lines)), "sh:go")])
    rows.append([_btn(ctx.t("btn_menu"), "sh:home")])
    _render(client, ctx, ctx.t("catalog", cart=_cart_text(ctx, lines)), rows)


def add_to_cart(client, ctx, pid):
    product = Product.objects.filter(pk=pid, active=True).first()
    if not product:
        return _answer(client, ctx.query, ctx.t("outdated"))
    cart = ctx.session.setdefault("cart", {})
    qty = cart.get(str(pid), 0)
    if qty >= product.max_qty:
        return _answer(client, ctx.query, ctx.t("max_qty", max=product.max_qty), alert=True)
    if str(pid) not in cart and len(cart) >= services.MAX_CART_LINES or sum(cart.values()) >= services.MAX_CART_UNITS:
        return _answer(client, ctx.query, ctx.t("cart_full"), alert=True)
    cart[str(pid)] = qty + 1
    ctx.save()
    _answer(client, ctx.query, ctx.t("added", title=_name(product)))
    catalog(client, ctx)


def cart_screen(client, ctx):
    lines = _cart_lines(ctx)
    if not lines:
        return catalog(client, ctx)
    rows = [[_btn(f"➖ {_name(p)} ×{q} · {p.price_kzt * q}₸", f"sh:rm:{p.pk}")] for p, q in lines]
    rows.append([_btn(ctx.t("btn_checkout", total=_total(lines)), "sh:go")])
    rows.append([_btn(ctx.t("btn_back"), "sh:cat")])
    _render(client, ctx, ctx.t("cart_title", total=_total(lines)), rows)


def remove_from_cart(client, ctx, pid):
    cart = ctx.session.setdefault("cart", {})
    if cart.get(str(pid), 0) > 1:
        cart[str(pid)] -= 1
    else:
        cart.pop(str(pid), None)
    ctx.save()
    _answer(client, ctx.query)
    cart_screen(client, ctx)


def ask_account(client, ctx):
    lines = _cart_lines(ctx)
    if not lines:
        _answer(client, ctx.query, ctx.t("cart_empty"))
        return catalog(client, ctx)
    ctx.session["await"] = "account"
    ctx.save()
    saved = list(StoreAccount.objects.filter(user=ctx.user).order_by("-created_at")[:5])
    rows = [[_btn(f"👤 {a.game_id} ({a.zone_id})" + (f" {a.nickname}" if a.nickname else ""), f"sh:acc:{a.pk}")] for a in saved]
    rows.append([_btn(ctx.t("btn_back"), "sh:cat"), _btn(ctx.t("btn_menu"), "sh:home")])
    text = ctx.t("ask_account", cart=f"{_cart_text(ctx, lines)}\n{_total(lines)} ₸", help=escape(buyer.ID_HELP))
    _render(client, ctx, text, rows)


def _nickname(lines, game_id, zone_id):
    """'' when unavailable; ValidationError when the account does not exist."""
    return str(fulfilment.verify_account(lines[0][0], game_id, zone_id) or "")[:100]


def set_account(client, ctx, raw):
    """Typed or saved account -> nickname check -> confirmation screen."""
    lines = _cart_lines(ctx)
    if not lines:
        return catalog(client, ctx)
    try:
        game_id, zone_id = services.parse_account(raw)
        nick = _nickname(lines, game_id, zone_id)
    except ValidationError as exc:
        _send(client, ctx.chat, f"❗️ {escape(exc.messages[0])}")
        return
    ctx.session["account"] = [game_id, zone_id, nick]
    ctx.session["await"] = None
    ctx.session.setdefault("wallet", True)
    ctx.save()
    confirm(client, ctx)


def confirm(client, ctx):
    lines = _cart_lines(ctx)
    account = ctx.session.get("account")
    if not lines or not account:
        return ask_account(client, ctx)
    game_id, zone_id, nick = account
    subtotal = _total(lines)
    coupon = loyalty.best_coupon(ctx.user)
    discount = subtotal * coupon.percent // 100 if coupon else 0
    bal = loyalty.balance(ctx.user)
    use_wallet = bool(ctx.session.get("wallet", True)) and bal > 0
    wallet = min(bal, subtotal - discount) if use_wallet else 0
    text = ctx.t("confirm", lines=escape("\n".join(f"• {_name(p)} ×{q} — {p.price_kzt * q} ₸" for p, q in lines)),
                 game=escape(game_id), zone=escape(zone_id),
                 nick=ctx.t("nick_ok", nick=escape(nick)) if nick else ctx.t("nick_unchecked"),
                 subtotal=subtotal,
                 discount=ctx.t("discount_line", percent=coupon.percent, label=escape(loyalty.coupon_label(coupon)), amount=discount) if discount else "",
                 wallet=ctx.t("wallet_line", amount=wallet) if wallet else "",
                 total=subtotal - discount - wallet)
    bonus = [buyer.BONUS_NOTE] if any(p.kind == Product.Kind.BONUS for p, _ in lines) else []
    if bonus:
        text += "\n\n" + escape(bonus[0])
    rows = [[_btn(ctx.t("btn_confirm"), "sh:ok")]]
    if bal > 0:
        rows.append([_btn(ctx.t("btn_wallet_off") if use_wallet else ctx.t("btn_wallet_on", balance=bal), "sh:w")])
    rows.append([_btn(ctx.t("btn_other_id"), "sh:go"), _btn(ctx.t("btn_cancel"), "sh:cat")])
    _render(client, ctx, text, rows)


def _pay_screen(ctx, order):
    cfg = StoreSettings.load()
    nick = f" · {escape(order.nickname)}" if order.nickname else ""
    lines = escape("\n".join(f"• {_name(p)} ×{q}" for p, q in order.lines()))
    if order.status != S.AWAITING_PAYMENT:
        text = ctx.t("created_wallet", code=order.code, lines=lines, game=escape(order.game_id), zone=escape(order.zone_id),
                     nick=nick, eta=escape(cfg.delivery_eta_text or "скоро"))
        return text, [[_btn(ctx.t("btn_orders"), "sh:my"), _btn(ctx.t("btn_menu"), "sh:home")]]
    until = timezone.localtime(order.expires_at).strftime("%H:%M") if order.expires_at else "—"
    text = ctx.t("created", code=order.code, lines=lines, game=escape(order.game_id), zone=escape(order.zone_id), nick=nick,
                 amount=order.amount_kzt, cashbox=escape(buyer.CASHBOX_NOTE), until=until)
    rows = []
    if cfg.kaspi_url:
        rows.append([{"text": ctx.t("btn_pay"), "url": cfg.kaspi_url}])
    else:
        text += "\n\n" + ctx.t("no_kaspi")
    rows += [[_btn(ctx.t("btn_paid"), f"sh:pd:{order.pk.hex}")],
             [_btn(ctx.t("btn_cancel_order"), f"sh:cx:{order.pk.hex}"), _btn(ctx.t("btn_menu"), "sh:home")]]
    return text, rows


def place_order(client, ctx):
    lines = _cart_lines(ctx)
    account = ctx.session.get("account")
    if not lines or not account:
        _answer(client, ctx.query, ctx.t("cart_empty"))
        return catalog(client, ctx)
    allowed, _ = rate_limits.consume(f"tg:{ctx.tg_id}", "store-bot-order", 10, 600)
    if not allowed:
        return _answer(client, ctx.query, ctx.t("too_many"), alert=True)
    game_id, zone_id, nick = account
    try:
        order = services.create_order(user=ctx.user, items=lines, game_id=game_id, zone_id=zone_id, nickname=nick,
                                      channel=Order.Channel.BOT, use_wallet=bool(ctx.session.get("wallet", True)))
    except PermissionDenied:
        return _answer(client, ctx.query, ctx.t("closed"), alert=True)
    except ValidationError as exc:
        return _answer(client, ctx.query, exc.messages[0], alert=True)
    StoreAccount.objects.update_or_create(user=ctx.user, game_id=order.game_id, zone_id=order.zone_id,
                                          defaults={"nickname": order.nickname or ""})
    ctx.session = {"cart": {}, "await": None}
    ctx.save()
    _answer(client, ctx.query, order.code)
    stickers.send(client, ctx.chat, "order_created")
    text, rows = _pay_screen(ctx, order)
    _render(client, ctx, text, rows)


def _order_for(user, hexid):
    try:
        return Order.objects.select_related("product").filter(pk=uuid.UUID(hexid), user=user).first()
    except ValueError:
        return None


def ask_reference(client, ctx, hexid):
    order = _order_for(ctx.user, hexid)
    order = buyer.settle_expiry(order) if order else None
    if order and order.status == S.EXPIRED:
        return _answer(client, ctx.query, ctx.t("expired"), alert=True)
    if not order or order.status != S.AWAITING_PAYMENT:
        return _answer(client, ctx.query, ctx.t("not_awaiting"), alert=True)
    # the operator finds the payment in Kaspi by amount and time, so no receipt number is asked (owner, 25.11.2026)
    try:
        order = services.transition(order, S.PAYMENT_REVIEW, role="customer", actor=ctx.user)
    except ValidationError as exc:
        return _answer(client, ctx.query, exc.messages[0], alert=True)
    except PermissionDenied:
        return _answer(client, ctx.query, ctx.t("not_found"), alert=True)
    if str(ctx.session.get("await") or "").startswith("ref:"):
        ctx.session["await"] = None
        ctx.save()
    _answer(client, ctx.query)
    _send(client, ctx.chat, ctx.t("reference_ok", code=order.code), [[_btn(ctx.t("btn_orders"), "sh:my"), _btn(ctx.t("btn_menu"), "sh:home")]])


def take_reference(client, ctx, hexid, text):
    order = _order_for(ctx.user, hexid)
    if not order:
        ctx.session["await"] = None
        ctx.save()
        return _send(client, ctx.chat, ctx.t("not_found"))
    try:
        order = services.transition(order, S.PAYMENT_REVIEW, role="customer", actor=ctx.user, payment_reference=text.strip()[:120])
    except ValidationError as exc:
        from .views_checkout import neutral_reference_error
        return _send(client, ctx.chat, ctx.t("reference_bad", error=escape(neutral_reference_error(exc))))
    except PermissionDenied:
        return _send(client, ctx.chat, ctx.t("not_found"))
    ctx.session["await"] = None
    ctx.save()
    _send(client, ctx.chat, ctx.t("reference_ok", code=order.code), [[_btn(ctx.t("btn_orders"), "sh:my"), _btn(ctx.t("btn_menu"), "sh:home")]])


def orders(client, ctx):
    buyer.settle_user(ctx.user)
    items = list(Order.objects.select_related("product").filter(user=ctx.user).order_by("-created_at")[:10])
    if not items:
        return _render(client, ctx, ctx.t("orders_empty"), [[_btn(ctx.t("btn_buy"), "sh:cat")], [_btn(ctx.t("btn_menu"), "sh:home")]])
    rows = [[_btn(f"{STATUS_ICON.get(o.status, '')} {o.code} · {o.subtotal} ₸ · {timezone.localtime(o.created_at):%d.%m}", f"sh:o:{o.pk.hex}")]
            for o in items]
    rows.append([_btn(ctx.t("btn_menu"), "sh:home")])
    _render(client, ctx, ctx.t("orders_title"), rows)


def details(client, ctx, hexid, cancel=False):
    order = _order_for(ctx.user, hexid)
    if not order:
        return _answer(client, ctx.query, ctx.t("not_found"))
    order = buyer.settle_expiry(order)
    if cancel:
        try:
            order = services.transition(order, S.CANCELLED, role="customer", actor=ctx.user)
            _answer(client, ctx.query, ctx.t("cancelled"))
        except (ValidationError, PermissionDenied):
            _answer(client, ctx.query, ctx.t("cant_cancel"), alert=True)
            order = _order_for(ctx.user, hexid)
    else:
        _answer(client, ctx.query)
    cfg = StoreSettings.load()
    extra = ""
    if order.discount_kzt:
        extra += f" (скидка −{order.discount_kzt} ₸)"
    if order.wallet_kzt:
        extra += f" · кошелёк {order.wallet_kzt} ₸ · Kaspi {order.amount_kzt} ₸"
    text = ctx.t("order_card", code=order.code, date=f"{timezone.localtime(order.created_at):%d.%m.%Y %H:%M}",
                 lines=escape("\n".join(f"• {_name(p)} ×{q}" for p, q in order.lines())),
                 game=escape(order.game_id), zone=escape(order.zone_id),
                 nick=f" · {escape(order.nickname)}" if order.nickname else "", amount=order.subtotal, extra=extra,
                 status=f"{STATUS_ICON.get(order.status, '')} {order.get_status_display()}", next=escape(buyer.next_step(order, cfg)))
    rows = []
    if order.status == S.AWAITING_PAYMENT:
        if cfg.kaspi_url:
            rows.append([{"text": ctx.t("btn_pay"), "url": cfg.kaspi_url}])
        rows.append([_btn(ctx.t("btn_paid"), f"sh:pd:{order.pk.hex}"), _btn(ctx.t("btn_cancel_order"), f"sh:cx:{order.pk.hex}")])
    rows.append([_btn(ctx.t("btn_again"), f"sh:re:{order.pk.hex}")])
    url = _support_url(cfg, f"Вопрос по заказу {order.code}")
    if url:
        rows.append([{"text": ctx.t("btn_support_order"), "url": url}])
    rows.append([_btn(ctx.t("btn_all_orders"), "sh:my"), _btn(ctx.t("btn_menu"), "sh:home")])
    _render(client, ctx, text, rows)


def reorder(client, ctx, hexid):
    order = _order_for(ctx.user, hexid)
    if not order:
        return _answer(client, ctx.query, ctx.t("not_found"))
    cart = {}
    for product, qty in order.lines():
        if product.active:
            cart[str(product.pk)] = min(qty, product.max_qty)
    if not cart:
        return _answer(client, ctx.query, ctx.t("outdated"), alert=True)
    ctx.session = {"cart": cart, "account": [order.game_id, order.zone_id, order.nickname], "await": None, "wallet": True}
    ctx.save()
    _answer(client, ctx.query)
    confirm(client, ctx)


def profile_screen(client, ctx):
    prof = loyalty.profile(ctx.user)
    delivered = Order.objects.filter(user=ctx.user, status=S.DELIVERED)
    spent = sum(a + w for a, w in delivered.values_list("amount_kzt", "wallet_kzt"))
    text = ctx.t("profile", tid=ctx.tg_id, since=f"{timezone.localtime(ctx.user.date_joined):%d.%m.%Y}", spent=spent, count=delivered.count())
    accounts = list(StoreAccount.objects.filter(user=ctx.user).order_by("-created_at")[:8])
    if not accounts:
        text += ctx.t("no_accounts")
    rows = [[_btn(f"🗑 {a.game_id} ({a.zone_id})" + (f" {a.nickname}" if a.nickname else ""), f"sh:da:{a.pk}")] for a in accounts]
    rows.append([_btn(ctx.t("btn_hide_on") if prof.hide_in_top else ctx.t("btn_hide_off"), "sh:hide")])
    rows.append([_btn(ctx.t("btn_lang"), "sh:lang"), _btn(ctx.t("btn_menu"), "sh:home")])
    _render(client, ctx, text, rows)


def wallet_screen(client, ctx):
    entries = list(ctx.user.wallet_entries.all()[:10])
    history = "\n".join(f"{timezone.localtime(e.created_at):%d.%m} {'+' if e.amount_kzt > 0 else ''}{e.amount_kzt} ₸ · "
                        f"{escape(e.get_kind_display())}" for e in entries) or ctx.t("wallet_empty")
    _render(client, ctx, ctx.t("wallet", balance=loyalty.balance(ctx.user), history=history),
            [[_btn(ctx.t("btn_bonus"), "sh:bn")], [_btn(ctx.t("btn_menu"), "sh:home")]])


def _ref_link(ctx):
    username = getattr(settings, "STORE_BOT_USERNAME", "") or "cqcstore_bot"
    return f"https://t.me/{username}?start={loyalty.ref_code(ctx.user)}"


def bonus_screen(client, ctx):
    cfg = StoreSettings.load()
    count, earned = loyalty.referrals(ctx.user)
    spent, nxt, pct = loyalty.next_tier(ctx.user)
    if not cfg.tiers_enabled:
        next_line = ""
    elif nxt:
        next_line = ctx.t("bonus_next", left=nxt - spent, pct=pct)
    else:
        next_line = ctx.t("bonus_max")
    tiers = loyalty.parse_tiers(cfg.tiers) if cfg.tiers_enabled else []
    if tiers:
        next_line += "\n" + ctx.t("tiers", tiers=", ".join(f"{a} ₸ → {p}%" for a, p in tiers))
    coupons = loyalty.coupons(ctx.user)
    coupon_text = "\n".join(f"• {c.percent}% — {escape(loyalty.coupon_label(c))}" for c in coupons) or ctx.t("no_coupons")
    link = _ref_link(ctx)
    text = ctx.t("bonus", link=link, disc=cfg.referral_discount_percent, cash=cfg.referral_cashback_percent, count=count,
                 earned=earned, spent=spent, next=next_line, coupons=coupon_text)
    share = f"https://t.me/share/url?url={quote(link)}&text={quote(ctx.t('share_text'))}"
    rows = []
    if cfg.referrals_enabled:
        rows.append([{"text": ctx.t("btn_share"), "url": share}])
    rows.append([_btn(ctx.t("btn_top"), "sh:top"), _btn(ctx.t("btn_menu"), "sh:home")])
    _render(client, ctx, text, rows)


def top_screen(client, ctx):
    top = loyalty.leaderboard()
    prizes = loyalty.prizes()
    medals = {1: "🥇", 2: "🥈", 3: "🥉"}
    rows_text = "\n".join(f"{medals.get(i, f'{i}.')} {escape(loyalty.display_name(u, hidden))} — {spent} ₸"
                          + (f" · 🎁 {prizes[i]} ₸" if i in prizes else "")
                          for i, (u, spent, hidden) in enumerate(top, 1)) or ctx.t("top_empty")
    place, spent = loyalty.place_of(ctx.user)
    me = (ctx.t("top_me", place=place, spent=spent) if place else ctx.t("top_me_none")) + f"\n🎖 {loyalty.rank_for(place)}"
    _render(client, ctx, ctx.t("top", rows=rows_text, me=me), [[_btn(ctx.t("btn_bonus"), "sh:bn"), _btn(ctx.t("btn_menu"), "sh:home")]])


def about_screen(client, ctx):
    cfg = StoreSettings.load()
    text = escape(cfg.about_text.strip()) if cfg.about_text.strip() else ctx.t("about_default")
    if cfg.delivery_eta_text:
        text += ctx.t("about_eta", eta=escape(cfg.delivery_eta_text))
    if cfg.refund_policy.strip():
        text += ctx.t("about_refund", refund=escape(cfg.refund_policy.strip()[:1500]))
    rows = []
    if cfg.reviews_url:
        rows.append([{"text": ctx.t("btn_reviews"), "url": cfg.reviews_url}])
    rows.append([_support_button(ctx, cfg), _btn(ctx.t("btn_menu"), "sh:home")])
    _render(client, ctx, text, rows)


# ---- dispatch ----------------------------------------------------------------------------------

def _callback(query, client):
    data = query.get("data") or ""
    if not data.startswith("sh:"):
        return False
    tg = query.get("from") or {}
    if not tg.get("id") or not query.get("id"):
        return False
    parts = data.split(":")
    action = parts[1] if len(parts) > 1 else ""
    chat = ((query.get("message") or {}).get("chat") or {}).get("id") or tg["id"]
    ctx, _ = _ctx(tg, chat, query)
    if action == "noop":
        return _answer(client, query) or True
    if action == "lang":
        prof = loyalty.profile(ctx.user)
        prof.lang = "kk" if prof.lang == "ru" else "ru"
        prof.save(update_fields=["lang"])
        ctx.lang = prof.lang
        _answer(client, query)
        menu(client, ctx)
        return True
    if not services.can_access_store(ctx.user):
        _answer(client, query, ctx.t("closed"), alert=True)
        return True
    try:
        if action == "home":
            _answer(client, query)
            menu(client, ctx)
        elif action == "cat":
            _answer(client, query)
            catalog(client, ctx)
        elif action == "a":
            add_to_cart(client, ctx, int(parts[2]))
        elif action == "rs":
            ctx.session["cart"] = {}
            ctx.save()
            _answer(client, query)
            catalog(client, ctx)
        elif action == "ct":
            _answer(client, query)
            cart_screen(client, ctx)
        elif action == "rm":
            remove_from_cart(client, ctx, int(parts[2]))
        elif action == "go":
            _answer(client, query)
            ask_account(client, ctx)
        elif action == "acc":
            acc = StoreAccount.objects.filter(pk=int(parts[2]), user=ctx.user).first()
            if not acc:
                return _answer(client, query, ctx.t("not_found")) or True
            _answer(client, query, ctx.t("checking"))
            set_account(client, ctx, f"{acc.game_id} ({acc.zone_id})")
        elif action == "w":
            ctx.session["wallet"] = not ctx.session.get("wallet", True)
            ctx.save()
            _answer(client, query)
            confirm(client, ctx)
        elif action == "ok":
            place_order(client, ctx)
        elif action == "pd":
            ask_reference(client, ctx, parts[2])
        elif action == "my":
            _answer(client, query)
            orders(client, ctx)
        elif action in ("o", "cx"):
            details(client, ctx, parts[2], cancel=action == "cx")
        elif action == "re":
            reorder(client, ctx, parts[2])
        elif action == "pr":
            _answer(client, query)
            profile_screen(client, ctx)
        elif action == "da":
            StoreAccount.objects.filter(pk=int(parts[2]), user=ctx.user).delete()
            _answer(client, query, ctx.t("account_saved_deleted"))
            profile_screen(client, ctx)
        elif action == "hide":
            prof = loyalty.profile(ctx.user)
            prof.hide_in_top = not prof.hide_in_top
            prof.save(update_fields=["hide_in_top"])
            _answer(client, query)
            profile_screen(client, ctx)
        elif action == "wl":
            _answer(client, query)
            wallet_screen(client, ctx)
        elif action == "bn":
            _answer(client, query)
            bonus_screen(client, ctx)
        elif action == "top":
            _answer(client, query)
            top_screen(client, ctx)
        elif action == "ab":
            _answer(client, query)
            about_screen(client, ctx)
        elif action == "sup":
            _answer(client, query, ctx.t("support_none"), alert=True)
        else:  # buttons of the previous bot version
            _answer(client, query, ctx.t("outdated"), alert=True)
    except (ValueError, IndexError):
        _answer(client, query, ctx.t("outdated"))
    return True


def _message(message, client):
    tg = message.get("from") or {}
    sender, chat = tg.get("id"), (message.get("chat") or {}).get("id")
    text = (message.get("text") or "").strip()
    if not sender or not chat or chat != sender or not text:
        return False
    store_bot = bool(getattr(client, "is_store_bot", False))
    parts = text.split()
    cmd = parts[0].split("@")[0].lower() if text.startswith("/") else ""
    payload = parts[1] if len(parts) > 1 else ""
    if cmd == "/start":
        if not store_bot and payload != "shop":
            return False  # the tournament bot's own /start (login, cashier)
        ctx, created = _ctx(tg, chat)
        inviter = loyalty.attach_referral(ctx.user, payload, created)
        if inviter:
            logger.info("store referral bound")
        if not services.can_access_store(ctx.user):
            _send(client, chat, ctx.t("closed"))
            return True
        ctx.session["await"] = None
        ctx.save()
        stickers.send(client, chat, "welcome")
        catalog(client, ctx) if payload == "shop" else menu(client, ctx)
        return True
    if cmd in COMMANDS:
        ctx, _ = _ctx(tg, chat)
        if not services.can_access_store(ctx.user):
            _send(client, chat, ctx.t("closed"))
        elif cmd == "/myorders":
            orders(client, ctx)
        elif cmd == "/diamonds":
            catalog(client, ctx)
        else:
            menu(client, ctx)
        return True
    if cmd:
        if store_bot:
            ctx, _ = _ctx(tg, chat)
            menu(client, ctx)
            return True
        return False
    # free text: only when we asked for it
    ctx, _ = _ctx(tg, chat, create=store_bot)
    if not ctx:
        return False
    waiting = ctx.session.get("await") or ""
    if waiting == "account":
        set_account(client, ctx, text)
        return True
    if waiting.startswith("ref:"):
        take_reference(client, ctx, waiting[4:], text)
        return True
    if store_bot:
        menu(client, ctx)
        return True
    return False


def handle(update, client):
    if update.get("message"):
        return _message(update["message"], client)
    if update.get("callback_query"):
        return _callback(update["callback_query"], client)
    return False

