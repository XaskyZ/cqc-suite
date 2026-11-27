# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from .models import Team, Tournament


def _lock(team):
    Tournament.objects.select_for_update().get(pk=team.tournament_id)
    return Team.objects.select_for_update().select_related("tournament").get(pk=team.pk)


@transaction.atomic
def check_in(team, actor_user):
    if not actor_user or not actor_user.is_authenticated or not actor_user.is_active:
        raise PermissionDenied("Войдите в аккаунт.")
    team = _lock(team)
    if not (actor_user.is_staff or team.captain_id == actor_user.pk):
        raise PermissionDenied("Чек-ин доступен только капитану команды или организатору.")
    tournament = team.tournament
    if team.status != Team.Status.CONFIRMED:
        raise ValidationError("Чек-ин доступен только допущенным командам.")
    if not tournament.checkin_opens_at:
        raise ValidationError("Чек-ин для этого турнира не предусмотрен.")
    if timezone.now() < tournament.checkin_opens_at:
        raise ValidationError("Чек-ин ещё не начался.")
    if tournament.matches.exists():
        raise ValidationError("Сетка уже сформирована; чек-ин закрыт.")
    if team.checked_in_at:
        return team
    team.checked_in_at = timezone.now()
    team.checked_in_by = actor_user
    team.save(update_fields=["checked_in_at", "checked_in_by"])
    if actor_user.pk != team.captain_id:
        _notify(team, "Организатор отметил вашу команду на чек-ине")
    return team


@transaction.atomic
def undo_check_in(team, actor_user):
    if not actor_user or not actor_user.is_authenticated or not actor_user.is_active or not actor_user.is_staff:
        raise PermissionDenied("Действие доступно только организатору.")
    team = _lock(team)
    if team.tournament.matches.exists():
        raise ValidationError("Сетка уже сформирована; отменить чек-ин нельзя.")
    if team.checked_in_at:
        team.checked_in_at = None
        team.checked_in_by = None
        team.save(update_fields=["checked_in_at", "checked_in_by"])
        _notify(team, "Организатор отменил чек-ин вашей команды")
    return team


def _notify(team, title):
    from .notifications import notify_users
    notify_users([team.captain_id], event_key=f"checkin:{team.pk}:{timezone.now().timestamp()}", title=title, path="/captain/")
