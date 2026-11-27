# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
"""Smile One "robot": buys with the shop's Smile Coin balance by repeating the site's own purchase requests.

Used when there is no reseller API key (SMILEONE_MODE=web). Smile One support told the owner to automate this
themselves. The flow below was read from the site's pagsmileShop.js on 2026-11-11 (Brazilian storefront):

  1. GET  /merchant/mobilelegends               -> hidden `_csrf` of form #ppay
  2. POST /merchant/mobilelegends/checkrole     {user_id, zone_id, pid, checkrole=1, ...} -> {code:200, username}
  3. POST /merchant/mobilelegends/query         {user_id, zone_id, pid, checkrole='', pay_methond, channel_method}
                                                -> {code:200, flowid}
  4. POST /merchant/mobilelegends/pay           form: _csrf, user_id, zone_id, pay_methond=smilecoin, product_id,
                                                channel_method=smilecoin, flowid, email, coupon_id

The reply of step 4 has NOT been observed yet, so success is decided by the account balance: it is read before and
after, and the purchase counts only if the balance dropped by about the expected price. Anything unclear is
reported as outcome_unknown and never retried.

Auth is the account's session cookie (SMILEONE_WEB_COOKIE, set by the owner in the hosting env; never logged).
If the session expired or the site asks for a human check, we stop: no login automation, no captcha solving.
"""
import http.cookies
import json
import re
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
from decimal import Decimal, InvalidOperation

from django.conf import settings

TIMEOUT = 20
SHOP_PATH = "/merchant/mobilelegends"
BALANCE_PATH = "/customer/recharge"
DEFAULT_PID = "13"  # any valid package works for a nickname check
CSRF_RE = re.compile(r'name="_csrf"\s+value="([^"]+)"')
BALANCE_RE = re.compile(r'class="remaining"[^>]*>\s*([0-9][0-9.,]*)\s*<')
HUMAN_CHECK_MARKERS = ("cf-challenge", "challenge-platform", "g-recaptcha", "h-captcha", "Just a moment")


def _error(*args, **kwargs):
    from .smileone import SmileOneError
    return SmileOneError(*args, **kwargs)


def has_credentials():
    return bool(settings.SMILEONE_WEB_COOKIE.strip())


class _Session:
    """One purchase = one object: keeps cookies the site sets along the way."""

    def __init__(self):
        self.base = settings.SMILEONE_BASE_URL.rstrip("/")
        self.cookies = {}
        jar = http.cookies.SimpleCookie()
        try:
            jar.load(settings.SMILEONE_WEB_COOKIE)
        except http.cookies.CookieError:
            pass
        for name, morsel in jar.items():
            self.cookies[name] = morsel.value
        if not self.cookies:  # tolerate a raw "a=b; c=d" header SimpleCookie could not parse
            for part in settings.SMILEONE_WEB_COOKIE.split(";"):
                if "=" in part:
                    name, value = part.split("=", 1)
                    self.cookies[name.strip()] = value.strip()

    def _request(self, path, data=None, ajax=False, write=False):
        if not self.cookies:
            raise _error("Робот Smile One не настроен (нет SMILEONE_WEB_COOKIE).")
        headers = {"User-Agent": settings.SMILEONE_WEB_USER_AGENT, "Accept-Language": "pt-BR,pt;q=0.9,en;q=0.8",
                   "Cookie": "; ".join(f"{k}={v}" for k, v in self.cookies.items()),
                   "Referer": self.base + SHOP_PATH}
        body = None
        if data is not None:
            body = urllib.parse.urlencode(data).encode("utf-8")
            headers["Content-Type"] = "application/x-www-form-urlencoded; charset=UTF-8"
            headers["Origin"] = self.base
        if ajax:
            headers["X-Requested-With"] = "XMLHttpRequest"
            headers["Accept"] = "application/json, text/javascript, */*; q=0.01"
            if data and data.get("_csrf"):
                headers["X-CSRF-Token"] = data["_csrf"]
        req = urllib.request.Request(self.base + path, data=body, headers=headers, method="POST" if body is not None else "GET")
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
                raw = resp.read()
                final_url = resp.geturl()
                for header in resp.headers.get_all("Set-Cookie") or []:
                    jar = http.cookies.SimpleCookie()
                    try:
                        jar.load(header)
                    except http.cookies.CookieError:
                        continue
                    for name, morsel in jar.items():
                        self.cookies[name] = morsel.value
        except urllib.error.HTTPError as exc:
            blocked = exc.code in (403, 429, 503)
            message = "Smile One не пустил робота (защита сайта)." if blocked else f"Smile One: HTTP {exc.code}"
            raise _error(message, outcome_unknown=write and not blocked, kind="network", status=exc.code) from None
        except (urllib.error.URLError, socket.timeout, TimeoutError, OSError):
            raise _error("Smile One не ответил (сеть/таймаут).", retryable=not write, outcome_unknown=write, kind="network") from None
        except ValueError:  # e.g. a control character in the configured cookie or user agent: nothing was sent
            raise _error("Робот Smile One настроен неверно: проверьте SMILEONE_WEB_COOKIE и SMILEONE_WEB_USER_AGENT.",
                         kind="session") from None
        text = raw.decode("utf-8", "replace")
        if "/customer/account/login" in final_url:
            raise _error("Сессия Smile One истекла: обновите SMILEONE_WEB_COOKIE.", kind="session", outcome_unknown=write)
        if any(marker in text[:6000] for marker in HUMAN_CHECK_MARKERS) and 'id="ppay"' not in text and "remaining" not in text:
            raise _error("Smile One просит проверку «я не робот». Робот остановлен, купите вручную.", kind="session",
                         outcome_unknown=write)
        return text, final_url

    def _json(self, path, data, write=False):
        text, _ = self._request(path, data, ajax=True, write=write)
        try:
            payload = json.loads(text)
            if not isinstance(payload, dict):
                raise ValueError
        except ValueError:
            raise _error("Smile One вернул непонятный ответ.", outcome_unknown=write, kind="network") from None
        return payload

    def csrf(self):
        text, _ = self._request(SHOP_PATH)
        found = CSRF_RE.search(text)
        if not found:
            raise _error("Smile One: не найдена форма покупки (возможно, сессия истекла).", kind="session")
        return found.group(1)

    def balance(self):
        text, _ = self._request(BALANCE_PATH)
        found = BALANCE_RE.search(text)
        if not found:
            raise _error("Smile One: не удалось прочитать баланс.", kind="network")
        try:
            return Decimal(found.group(1).replace(",", ""))
        except InvalidOperation:
            raise _error("Smile One: не удалось прочитать баланс.", kind="network") from None

    def check_role(self, csrf, game_id, zone_id, pid, pay=""):
        data = self._json(SHOP_PATH + "/checkrole", {"user_id": game_id, "zone_id": zone_id, "pid": pid, "checkrole": "1",
                                                     "pay_methond": pay, "channel_method": pay, "_csrf": csrf})
        if str(data.get("code")) != "200":
            raise _error(f"Smile One: {str(data.get('info') or data.get('message') or 'аккаунт не найден')[:200]}", kind="api",
                         status=data.get("code"))
        return str(data.get("username") or "")[:100]


def get_role(game_id, zone_id, productid=None):
    session = _Session()
    nick = session.check_role(session.csrf(), game_id, zone_id, productid or DEFAULT_PID)
    if not nick:
        raise _error("Аккаунт не найден.", kind="api")
    return nick


def query_points():
    return str(_Session().balance())


def create_order(game_id, zone_id, productid, expected_coins=None):
    """Buy one package with Smile Coins. -> reference string. Never retries the payment step."""
    session = _Session()
    csrf = session.csrf()
    before = session.balance()
    if expected_coins is not None and before < Decimal(expected_coins):
        raise _error(f"На балансе Smile One {before} SC, нужно {expected_coins} SC.", kind="api")
    nick = session.check_role(csrf, game_id, zone_id, productid, pay="smilecoin")
    query = session._json(SHOP_PATH + "/query", {"user_id": game_id, "zone_id": zone_id, "pid": productid, "checkrole": "",
                                                "pay_methond": "smilecoin", "channel_method": "smilecoin", "_csrf": csrf})
    if str(query.get("code")) != "200" or not query.get("flowid"):
        raise _error(f"Smile One не создал заказ: {str(query.get('info') or query.get('message') or 'ошибка')[:200]}", kind="api",
                     status=query.get("code"))
    flowid = str(query["flowid"])
    # ---- point of no return: from here every failure is "outcome unknown" unless the balance proves otherwise ----
    pay_error = None
    try:
        session._request(SHOP_PATH + "/pay", {"_csrf": csrf, "user_id": game_id, "zone_id": zone_id, "pay_methond": "smilecoin",
                                              "product_id": productid, "channel_method": "smilecoin", "flowid": flowid,
                                              "email": "", "coupon_id": ""}, write=True)
    except Exception as exc:  # noqa: BLE001 - decided by the balance below
        pay_error = exc
    after = None
    for delay in (1.5, 3):
        time.sleep(delay)
        try:
            after = session.balance()
        except Exception:  # noqa: BLE001
            continue
        if after < before:
            break
    if after is None:
        raise _error("Покупка отправлена, но баланс прочитать не удалось.", outcome_unknown=True, kind="network")
    spent = before - after
    if spent <= 0:
        reason = getattr(pay_error, "message", "") or "монеты не списаны"
        raise _error(f"Smile One не провёл покупку: {reason}", kind="api")
    if expected_coins is not None:
        expected = Decimal(expected_coins)
        if not (expected * Decimal("0.5") <= spent <= expected * Decimal("1.5")):
            raise _error(f"Списано {spent} SC вместо ~{expected} SC.", outcome_unknown=True, kind="network")
    return f"web:{flowid}:{spent}SC:{nick}"[:120]
