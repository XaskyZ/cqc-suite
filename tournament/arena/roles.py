# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
"""Match manager: a helper who runs match day (scores, technical losses, start, lobby, reports)
without the organizer's access to payments, teams, users or the bracket structure."""
from functools import wraps

from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import Group
from django.core.exceptions import PermissionDenied

MATCH_MANAGER_GROUP = "match_manager"


def manager_group():
    return Group.objects.get_or_create(name=MATCH_MANAGER_GROUP)[0]


def is_match_manager(user):
    return bool(user and user.is_authenticated and user.is_active and user.groups.filter(name=MATCH_MANAGER_GROUP).exists())


def can_manage_matches(user):
    """Organizer or match manager."""
    return bool(user and user.is_authenticated and user.is_active and (user.is_staff or is_match_manager(user)))


def require_match_staff(actor):
    if not can_manage_matches(actor):
        raise PermissionDenied("Действие доступно только организатору или менеджеру матчей.")


def require_fresh_match_staff(actor):
    """Re-read the rights from the database inside the transaction (they may have been revoked)."""
    require_match_staff(actor)
    fresh = get_user_model().objects.filter(pk=actor.pk, is_active=True).first()
    if not fresh or not (fresh.is_staff or fresh.groups.filter(name=MATCH_MANAGER_GROUP).exists()):
        raise PermissionDenied("Права изменились. Войдите повторно.")


def match_staff_only(view):
    @wraps(view)
    @login_required
    def wrapped(request, *args, **kwargs):
        if not can_manage_matches(request.user):
            raise PermissionDenied("Раздел доступен только организатору или менеджеру матчей.")
        return view(request, *args, **kwargs)
    return wrapped
