# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
"""Smile One partner (reseller) API client.

!!! VERIFY WITH OFFICIAL DOCS !!!
Everything here (endpoints, parameter names, signature scheme, response field names) comes from an
UNOFFICIAL copy of the Smile One API docs. All protocol knowledge is isolated in this module so it is
easy to adjust. Check against the official partner documentation / sandbox before enabling.

Assumed protocol: POST form-encoded to {base}/smilecoin/api/<method>, params include uid, email, time
and sign. sign = md5(md5(sorted "k=v" joined by "&" + "&" + key)). JSON reply: {"status": 200, "message": ...}.
The key and signatures are never logged or put into error messages.
"""
import hashlib
import json
import logging
import socket
import time
import urllib.error
import urllib.parse
import urllib.request

from django.conf import settings
from django.core.cache import cache

logger = logging.getLogger(__name__)

TIMEOUT = 15
GAME = "mobilelegends"
OK_STATUS = 200


class SmileOneError(Exception):
    """kind: 'api' (supplier answered with an error), 'network' (no/garbled answer).

    retryable: safe to repeat the same call. outcome_unknown: request may have reached the supplier
    (timeout / broken reply) so the effect of a write call is unknown.
    """

    def __init__(self, message, *, retryable=False, outcome_unknown=False, kind="api", status=None):
        super().__init__(message)
        self.message = message
        self.retryable = retryable
        self.outcome_unknown = outcome_unknown
        self.kind = kind
        self.status = status


def is_enabled():
    return bool(settings.SMILEONE_ENABLED)


def web_mode():
    """True = no API key: the robot repeats the site's own purchase requests with the account session."""
    return settings.SMILEONE_MODE == "web"


def has_credentials():
    if web_mode():
        from . import smileweb
        return smileweb.has_credentials()
    return bool(settings.SMILEONE_UID and settings.SMILEONE_EMAIL and settings.SMILEONE_KEY)


def is_configured():
    return is_enabled() and has_credentials()


def sign(params, key):
    """VERIFY: md5(md5(sorted k=v & ... & + key))."""
    base = "&".join(f"{k}={params[k]}" for k in sorted(params)) + "&" + key
    return hashlib.md5(hashlib.md5(base.encode("utf-8")).hexdigest().encode("utf-8")).hexdigest()


def _post(method, extra=None, timeout=TIMEOUT):
    if not has_credentials():
        raise SmileOneError("Smile One API не настроен.")
    params = {"uid": settings.SMILEONE_UID, "email": settings.SMILEONE_EMAIL, "time": str(int(time.time()))}
    params.update({k: str(v) for k, v in (extra or {}).items()})
    params["sign"] = sign(params, settings.SMILEONE_KEY)
    url = settings.SMILEONE_BASE_URL.rstrip("/") + "/smilecoin/api/" + method
    req = urllib.request.Request(url, data=urllib.parse.urlencode(params).encode("utf-8"), method="POST",
                                 headers={"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
    except urllib.error.HTTPError as exc:
        raise SmileOneError(f"Smile One: HTTP {exc.code}", retryable=exc.code >= 500, outcome_unknown=exc.code >= 500,
                            kind="network", status=exc.code) from None
    except (urllib.error.URLError, socket.timeout, TimeoutError, OSError):
        raise SmileOneError("Smile One не ответил (сеть/таймаут).", retryable=True, outcome_unknown=True, kind="network") from None
    try:
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError
    except (ValueError, UnicodeDecodeError):
        raise SmileOneError("Smile One вернул непонятный ответ.", outcome_unknown=True, kind="network") from None
    status = data.get("status")
    if str(status) != str(OK_STATUS):
        message = str(data.get("message") or "ошибка")[:200]
        raise SmileOneError(f"Smile One: {message} (status {status})", kind="api", status=status)
    return data


def _first(data, *names):
    if not isinstance(data, dict):
        return None
    for name in names:
        value = data.get(name)
        if value not in (None, ""):
            return value
    inner = data.get("data")
    if isinstance(inner, dict):
        return _first(inner, *names)
    return None


def _find_dicts(node):
    """First list of dicts anywhere in the reply (the product list location is unverified)."""
    if isinstance(node, list) and node and all(isinstance(i, dict) for i in node):
        return node
    if isinstance(node, dict):
        for value in node.values():
            found = _find_dicts(value)
            if found:
                return found
    return []


def product_list():
    """-> list of {"id", "name", "price"} (best effort; unknown keys fall back to ''). VERIFY field names."""
    if web_mode():
        raise SmileOneError("В режиме робота список товаров не загружается: ID товаров уже заполнены в каталоге.")
    data = _post("productlist", {"product": GAME})
    rows = []
    for item in _find_dicts(data):
        rows.append({"id": str(_first(item, "id", "productid", "product_id", "spu") or ""),
                     "name": str(_first(item, "spu", "name", "title", "product_name") or ""),
                     "price": str(_first(item, "price", "cost", "amount") or "")})
    return rows


def get_role(game_id, zone_id, productid=None):
    """-> nickname. Raises SmileOneError (kind 'api' = account not found, 'network' = unavailable)."""
    if web_mode():
        from . import smileweb
        return smileweb.get_role(game_id, zone_id, productid)
    extra = {"userid": game_id, "zoneid": zone_id, "product": GAME}
    if productid:
        extra["productid"] = productid
    data = _post("getrole", extra, timeout=8)
    nick = _first(data, "username", "nickname", "role", "role_name")
    if not nick:
        raise SmileOneError("Аккаунт не найден.", kind="api")
    return str(nick)[:100]


def create_order(game_id, zone_id, productid, expected_coins=None):
    """-> supplier order id. Raises SmileOneError; outcome_unknown=True means the purchase may have happened."""
    if web_mode():
        from . import smileweb
        return smileweb.create_order(game_id, zone_id, productid, expected_coins)
    data = _post("createorder", {"userid": game_id, "zoneid": zone_id, "product": GAME, "productid": productid})
    ref = _first(data, "order_id", "orderid", "id")
    if ref is None:
        raise SmileOneError("Smile One не вернул номер заказа.", outcome_unknown=True, kind="network")
    return str(ref)[:120]


def query_points():
    """-> balance (string as returned). VERIFY the field name."""
    if web_mode():
        from . import smileweb
        return smileweb.query_points()
    data = _post("querypoints", {"product": GAME})
    value = _first(data, "smile_points", "points", "balance", "smilecoin")
    return str(value if value is not None else "?")


def cached_balance():
    """-> (balance or None, error or ''). Cached 60s (errors too, to stay fast). Only when configured."""
    if not is_configured():
        return None, ""
    hit = cache.get("smileone-balance")
    if hit is not None:
        return hit
    try:
        result = (query_points(), "")
    except SmileOneError as exc:
        result = (None, exc.message)
    cache.set("smileone-balance", result, 60)
    return result
