# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
"""Shared helpers for console tabs. Tabs must use console_view + render_tab."""
from functools import wraps

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import render

from ..models import Tournament
from .tabs import TABS


def get_tournament():
    return Tournament.objects.order_by("pk").first()


JUDGE_TABS = {"league"}  # tabs open to match managers without staff rights (league moderators)


def console_view(view=None, *, superuser=False, judge=False):
    """Staff-only (optionally superuser-only) guard for console views; judge=True also lets match managers in."""
    def decorate(func):
        @wraps(func)
        @login_required
        def wrapped(request, *args, **kwargs):
            user = request.user
            from ..roles import can_manage_matches
            allowed = user.is_staff or (judge and can_manage_matches(user))
            if not user.is_active or not allowed or (superuser and not user.is_superuser):
                raise PermissionDenied("Раздел доступен только организатору.")
            return func(request, *args, **kwargs)
        return wrapped
    return decorate(view) if view else decorate


def render_tab(request, slug, template, context=None, *, title=None, status=200):
    user = request.user
    tabs = [{"slug": s, "title": t, "active": s == slug} for s, t, su in TABS
            if (not su or user.is_superuser) and (user.is_staff or s in JUDGE_TABS)]
    current = next((t for s, t, _ in TABS if s == slug), "")
    from store.services import is_store_admin
    ctx = {"store_team": is_store_admin(request.user), "console_tabs": tabs, "console_slug": slug, "console_title": title or current, "tournament": get_tournament()}
    ctx.update(context or {})
    return render(request, template, ctx, status=status)
