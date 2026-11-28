"""Buyer side extras: Telegram-only accounts, profile, wallet (spend-only credit), referrals, one-time discounts.

Rules (rates live in StoreSettings, defaults copy the market: 1% cashback, 3% one-time discount both ways,
monthly spend thresholds 10k/50k/100k/250k -> 3/5/7/10% one-time discounts):
- A friend who came by a referral link gets a one-time discount right away; the inviter gets the same
  discount once the friend's first order is delivered, plus cashback to the wallet from every delivered order.
- Each monthly threshold (Asia/Almaty calendar month, delivered orders) gives one coupon; the biggest is used first.
- An order takes at most one coupon. A cancelled/expired order gives the coupon and the wallet part back.
All money movements are append-only WalletEntry rows; nothing is ever deleted.
"""
import logging
import re
import uuid

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Sum
from django.utils import timezone

from arena.models import TelegramIdentity

from .models import Coupon, Order, StoreProfile, StoreSettings, WalletEntry

logger = logging.getLogger(__name__)
S = Order.Status
REF_PREFIX = "ref_"
_ref_re = re.compile(r"^ref_(\d{1,12})$")


# ---- accounts --------------------------------------------------------------------------------

def ensure_user(tg):
    """User behind a Telegram account; creates a Telegram-only account on first contact (same shape as the
    site's Telegram login: random username, no password). Returns (user, created)."""
    tid = int(tg["id"])
    identity = TelegramIdentity.objects.select_related("user").filter(telegram_id=tid).first()
    if identity:
        return identity.user, False
    names = {"username": str(tg.get("username") or "")[:64], "first_name": str(tg.get("first_name") or "")[:150],
             "last_name": str(tg.get("last_name") or "")[:150]}
    try:
        with transaction.atomic():
            user = get_user_model().objects.create_user(username=f"telegram_{uuid.uuid4().hex}", password=None,
                                                        first_name=names["first_name"], last_name=names["last_name"])
            TelegramIdentity.objects.create(user=user, telegram_id=tid, **names)
    except IntegrityError:  # created concurrently by another update
        return TelegramIdentity.objects.select_related("user").get(telegram_id=tid).user, False
    return user, True


def profile(user, lock=False):
    qs = StoreProfile.objects.select_for_update() if lock else StoreProfile.objects
    try:
        return qs.get(user=user)
    except StoreProfile.DoesNotExist:
        try:
            with transaction.atomic():
                StoreProfile.objects.create(user=user)
        except IntegrityError:
            pass
        return qs.get(user=user)


def ref_code(user):
    return f"{REF_PREFIX}{user.pk}"


def is_ref_payload(payload):
    return bool(_ref_re.match(payload or ""))


def attach_referral(user, payload, is_new):
    """Bind a new buyer to the inviter from /start ref_<id>. Only for accounts created just now (no
    retro-binding), never to oneself. Gives the friend the welcome coupon. Returns the inviter or None."""
    cfg = StoreSettings.load()
    match = _ref_re.match(payload or "")
    if not (match and is_new and cfg.referrals_enabled):
        return None
    inviter = get_user_model().objects.filter(pk=int(match.group(1)), is_active=True).first()
    if not inviter or inviter.pk == user.pk:
        return None
    with transaction.atomic():
        prof = profile(user, lock=True)
        if prof.referred_by_id:
            return None
        prof.referred_by = inviter
        prof.save(update_fields=["referred_by"])
        if cfg.referral_discount_percent:
            Coupon.objects.get_or_create(user=user, source="ref_welcome", defaults={"percent": cfg.referral_discount_percent})
    return inviter


def referrals(user):
    """(invited count, earned cashback ₸)."""
    count = StoreProfile.objects.filter(referred_by=user).count()
    earned = WalletEntry.objects.filter(user=user, kind=WalletEntry.Kind.CASHBACK).aggregate(s=Sum("amount_kzt"))["s"] or 0
    return count, earned


# ---- wallet ----------------------------------------------------------------------------------

def balance(user):
    return WalletEntry.objects.filter(user=user).aggregate(s=Sum("amount_kzt"))["s"] or 0


def credit(user, amount, kind, *, order=None, note="", actor=None):
    if not amount:
        return None
    return WalletEntry.objects.create(user=user, kind=kind, amount_kzt=int(amount), order=order, note=note[:300], actor=actor)


# ---- discounts ------------------------------------------------------------------------------

def parse_tiers(text):
    out = []
    for part in (text or "").split(","):
        if "=" in part:
            try:
                amount, pct = (int(x.strip()) for x in part.split("=", 1))
            except ValueError:
                continue
            if amount > 0 and 0 < pct < 100:
                out.append((amount, pct))
    return sorted(out)


def prizes():
    """{place: ₸} from StoreSettings.top_prizes; empty when not configured."""
    out = {}
    for part in (StoreSettings.load().top_prizes or "").split(","):
        if "=" in part:
            try:
                place, amount = (int(x.strip()) for x in part.split("=", 1))
            except ValueError:
                continue
            if 1 <= place <= 100 and amount > 0:
                out[place] = amount
    return out


RANKS = [(10, "Мифический Бессмертный"), (50, "Мифическая Слава"), (100, "Мифическая Честь"), (300, "Мифический"),
         (700, "Легенда"), (2000, "Эпик"), (5000, "Грандмастер"), (None, "Мастер")]


def rank_for(place):
    """MLBB-style rank by monthly place (None = no purchases this month)."""
    if not place:
        return RANKS[-1][1]
    for limit, name in RANKS:
        if limit is None or place <= limit:
            return name
    return RANKS[-1][1]


def place_of(user, now=None):
    """(place, spent) of the user in this month's ranking; place None without delivered purchases."""
    rows = {}
    for uid, a, w in Order.objects.filter(status=S.DELIVERED, delivered_at__gte=_month_start(now), user__isnull=False
                                          ).values_list("user_id", "amount_kzt", "wallet_kzt"):
        rows[uid] = rows.get(uid, 0) + a + w
    spent = rows.get(user.pk, 0)
    if not spent:
        return None, 0
    return 1 + sum(1 for v in rows.values() if v > spent), spent


def best_coupon(user):
    return Coupon.objects.filter(user=user, order__isnull=True).order_by("-percent", "created_at").first()


def coupons(user):
    return list(Coupon.objects.filter(user=user, order__isnull=True).order_by("-percent", "created_at"))


def _month_start(now=None):
    local = timezone.localtime(now or timezone.now())
    return local.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def month_spend(user, now=None):
    """Delivered spend this calendar month (what the buyer actually paid: Kaspi + wallet)."""
    rows = Order.objects.filter(user=user, status=S.DELIVERED, delivered_at__gte=_month_start(now)).values_list("amount_kzt", "wallet_kzt")
    return sum(a + w for a, w in rows)


def next_tier(user, now=None):
    """(spent this month, next threshold or None, its percent)."""
    spent = month_spend(user, now)
    for amount, pct in parse_tiers(StoreSettings.load().tiers):
        if spent < amount:
            return spent, amount, pct
    return spent, None, None


def leaderboard(now=None, limit=10):
    """Monthly top by delivered spend: [(user, spent, hidden)]."""
    rows = {}
    for uid, a, w in Order.objects.filter(status=S.DELIVERED, delivered_at__gte=_month_start(now), user__isnull=False
                                          ).values_list("user_id", "amount_kzt", "wallet_kzt"):
        rows[uid] = rows.get(uid, 0) + a + w
    top = sorted(rows.items(), key=lambda x: -x[1])[:limit]
    users = {u.pk: u for u in get_user_model().objects.filter(pk__in=[u for u, _ in top]).select_related("telegram_identity")}
    hidden = set(StoreProfile.objects.filter(user_id__in=users, hide_in_top=True).values_list("user_id", flat=True))
    return [(users[uid], spent, uid in hidden) for uid, spent in top if uid in users]


def display_name(user, hidden=False):
    ident = getattr(user, "telegram_identity", None)
    name = (ident.first_name if ident and ident.first_name else "") or user.first_name or (f"@{ident.username}" if ident and ident.username else "Игрок")
    if hidden:
        return name[:1] + "***"
    return name[:3] + "***" if len(name) > 3 else name


# ---- order hooks (called from services inside the order's transaction) ------------------------

def take_for_order(user, subtotal, use_wallet):
    """Lock the buyer's profile, pick the best coupon and the wallet part. Returns (discount, wallet, coupon)."""
    if not user or not user.is_authenticated:
        return 0, 0, None
    profile(user, lock=True)  # serialises wallet spends of one buyer
    coupon = Coupon.objects.select_for_update().filter(user=user, order__isnull=True).order_by("-percent", "created_at").first()
    discount = subtotal * coupon.percent // 100 if coupon else 0
    if coupon and not discount:
        coupon = None
    wallet = min(balance(user), subtotal - discount) if use_wallet else 0
    return discount, max(wallet, 0), coupon


def preview(user, subtotal):
    """Side-effect free, lock-free twin of take_for_order without the wallet: (discount, coupon, total)."""
    if not user or not user.is_authenticated:
        return 0, None, subtotal
    coupon = best_coupon(user)
    discount = subtotal * coupon.percent // 100 if coupon else 0
    if coupon and not discount:
        coupon = None
    return discount, coupon, subtotal - discount


def bind_order(order, coupon):
    if coupon:
        Coupon.objects.filter(pk=coupon.pk, order__isnull=True).update(order=order)
    if order.wallet_kzt:
        credit(order.user, -order.wallet_kzt, WalletEntry.Kind.SPEND, order=order, note=f"Оплата {order.code}")


def on_status(order, before, after, actor=None):
    """Side effects of a status change. Runs inside services.transition's transaction."""
    if after in (S.CANCELLED, S.EXPIRED) and before != S.EXPIRED:
        Coupon.objects.filter(order=order).update(order=None)
        if order.wallet_kzt:
            credit(order.user, order.wallet_kzt, WalletEntry.Kind.RETURN, order=order, note=f"Возврат: {order.code} отменён")
    elif before == S.EXPIRED and after in (S.PAID, S.PAYMENT_REVIEW):
        _revive(order, actor)
    elif after == S.REFUNDED and order.wallet_kzt:
        credit(order.user, order.wallet_kzt, WalletEntry.Kind.RETURN, order=order, note=f"Возврат по {order.code}", actor=actor)
    elif after == S.DELIVERED and order.user_id:
        _rewards(order)


def _revive(order, actor=None):
    """A late payment revives an expired order: expiry returned the wallet part and freed the coupon, take both again.
    Raises ValidationError (the transition rolls back) if the buyer can no longer cover the wallet part."""
    from .models import OrderEvent
    if order.user_id:
        user = order.user
        profile(user, lock=True)
        if order.wallet_kzt:
            if balance(user) < order.wallet_kzt:
                raise ValidationError(f"На кошельке покупателя недостаточно средств ({balance(user)} ₸ из {order.wallet_kzt} ₸): "
                                      "заказ нельзя оплатить после истечения.")
            credit(user, -order.wallet_kzt, WalletEntry.Kind.SPEND, order=order, note=f"Оплата {order.code} (после истечения)")
        if order.discount_kzt:
            created = order.events.filter(action="created").first()
            source = (created.data or {}).get("coupon") if created else None
            coupon = Coupon.objects.select_for_update().filter(user=user, source=source).first() if source else None
            if coupon and coupon.order_id is None:
                coupon.order = order
                coupon.save(update_fields=["order"])
            else:
                OrderEvent.objects.create(
                    order=order, actor=actor if actor and actor.is_authenticated else None, action="coupon_not_restored",
                    note="Купон не привязан обратно: " + ("уже использован в другом заказе" if coupon else "купон не найден")
                         + f". Скидка {order.discount_kzt} ₸ оставлена.", data={"discount": order.discount_kzt})


def _rewards(order):
    cfg = StoreSettings.load()
    paid = order.amount_kzt + order.wallet_kzt
    prof = StoreProfile.objects.filter(user_id=order.user_id).select_related("referred_by").first()
    inviter = prof.referred_by if prof and cfg.referrals_enabled else None
    if inviter and inviter.is_active:
        cash = paid * cfg.referral_cashback_percent // 100
        if cash and not WalletEntry.objects.filter(order=order, kind=WalletEntry.Kind.CASHBACK).exists():
            credit(inviter, cash, WalletEntry.Kind.CASHBACK, order=order, note=f"{cfg.referral_cashback_percent}% от {order.code}")
        first = not Order.objects.filter(user_id=order.user_id, status=S.DELIVERED).exclude(pk=order.pk).exists()
        if first and cfg.referral_discount_percent:
            Coupon.objects.get_or_create(user=inviter, source=f"ref_bonus:{order.user_id}",
                                         defaults={"percent": cfg.referral_discount_percent})
    if cfg.tiers_enabled:
        month = _month_start().strftime("%Y-%m")
        spent = month_spend(order.user)
        for amount, pct in parse_tiers(cfg.tiers):
            if spent >= amount:
                Coupon.objects.get_or_create(user_id=order.user_id, source=f"tier:{month}:{amount}", defaults={"percent": pct})


def coupon_label(coupon):
    src = coupon.source
    if src == "ref_welcome":
        return "приветственная (реферал)"
    if src.startswith("ref_bonus"):
        return "за приглашённого друга"
    if src.startswith("tier:"):
        try:
            return f"за покупки от {int(src.rsplit(':', 1)[1]):,} ₸".replace(",", " ")
        except ValueError:
            pass
    return "скидка"

