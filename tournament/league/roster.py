# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
"""Roster changes from the judge console: captain, players, moving a team between leagues of the same season.

Every change is written to the match-independent journal (MatchEvent needs a match), so it goes to the admin LogEntry."""
import re

from django.contrib.admin.models import ADDITION, CHANGE, DELETION, LogEntry
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Q

from .models import League, LeagueMatch, LeaguePlayer, LeagueTeam
from .services import require_judge

DISCORD_RE = re.compile(r"^\d{15,22}$")
ROLES = {value for value, _ in LeaguePlayer.Role.choices}


def _log(actor, obj, flag, text):
    LogEntry.objects.create(user_id=actor.pk, content_type_id=ContentType.objects.get_for_model(type(obj)).pk,
                            object_id=str(obj.pk), object_repr=str(obj)[:200], action_flag=flag, change_message=text[:2000])


def _discord(value, label):
    value = (value or "").strip()
    if value and not DISCORD_RE.match(value):
        raise ValidationError(f"{label}: Discord ID — это 15–22 цифры.")
    return value


def _stars(value):
    value = str(value or "").strip()
    if not value:
        return None
    if not value.isdigit() or int(value) > 2000:
        raise ValidationError("Звёзды — целое число от 0 до 2000.")
    return int(value)


@transaction.atomic
def edit_team(team, actor, *, captain_discord_id, captain_name, emoji):
    require_judge(actor)
    team = LeagueTeam.objects.select_for_update().get(pk=team.pk)
    before = (team.captain_discord_id, team.captain_name, team.emoji)
    team.captain_discord_id = _discord(captain_discord_id, "Капитан")
    team.captain_name = (captain_name or "").strip()[:100]
    team.emoji = (emoji or "").strip()[:16]
    team.save()  # a new captain Discord ID unlinks the old captain account and rotates the claim link
    _log(actor, team, CHANGE, f"Команда: капитан {before[0] or '—'} → {team.captain_discord_id or '—'}, "
                              f"имя {before[1] or '—'} → {team.captain_name or '—'}")
    return team


@transaction.atomic
def save_player(team, actor, *, player_id=None, nickname, role, discord_id, stars):
    require_judge(actor)
    nickname = (nickname or "").strip()[:100]
    if not nickname:
        raise ValidationError("Укажите ник игрока.")
    if role not in ROLES:
        raise ValidationError("Выберите роль игрока.")
    discord_id = _discord(discord_id, nickname)
    if player_id:
        player = LeaguePlayer.objects.select_for_update().get(pk=player_id, team=team)
        flag, text = CHANGE, f"Игрок изменён: {player.nickname} → {nickname}"
        if player.discord_id != discord_id:
            player.user = None  # another Discord account: the site account link is re-made on its next sign-in
    else:
        order = (LeaguePlayer.objects.filter(team=team).order_by("-order").values_list("order", flat=True).first() or 0) + 1
        player = LeaguePlayer(team=team, order=order)
        flag, text = ADDITION, f"Игрок добавлен: {nickname}"
    player.nickname, player.role, player.discord_id, player.stars = nickname, role, discord_id, _stars(stars)
    player.save()
    _log(actor, player, flag, f"{team.name}. {text}")
    return player


def _in_open_lineup(player):
    open_ = LeagueMatch.objects.filter(Q(home=player.team) | Q(away=player.team), status=LeagueMatch.Status.SCHEDULED)
    return any(player.pk in (m.lineup_home or []) + (m.lineup_away or []) for m in open_)


@transaction.atomic
def remove_player(player, actor):
    require_judge(actor)
    player = LeaguePlayer.objects.select_for_update().select_related("team").get(pk=player.pk)
    if _in_open_lineup(player):
        raise ValidationError(f"{player.nickname} заявлен в состав на несыгранный матч. Сначала капитан меняет состав.")
    _log(actor, player, DELETION, f"{player.team.name}. Игрок удалён: {player.nickname} ({player.get_role_display()}, Discord {player.discord_id or '—'})")
    player.delete()


@transaction.atomic
def move_team(team, actor, tier):
    """Between leagues of the same season, only while the team has no matches (before the schedule is made)."""
    require_judge(actor)
    team = LeagueTeam.objects.select_for_update().select_related("league").get(pk=team.pk)
    target = League.objects.filter(season=team.league.season, tier=tier).first()
    if not target:
        raise ValidationError("Такой лиги в сезоне нет.")
    if target.pk == team.league_id:
        return team
    if LeagueMatch.objects.filter(Q(home=team) | Q(away=team)).exists():
        raise ValidationError("У команды уже есть матчи в расписании. Переводить можно до создания расписания или в новом сезоне.")
    if target.matches.exists():
        raise ValidationError(f"В лиге {tier} уже есть расписание. Сначала удалите его или переводите в новом сезоне.")
    old = team.league.get_tier_display()
    team.league = target
    try:
        with transaction.atomic():
            team.save(update_fields=["league"])
    except IntegrityError:
        raise ValidationError(f"В лиге {tier} уже есть команда с таким названием.") from None
    _log(actor, team, CHANGE, f"Команда переведена: {old} → {target.get_tier_display()}")
    return team
