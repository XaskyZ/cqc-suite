# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
"""Link league captains and players to site accounts by their Discord ID (DiscordIdentity), or by a captain link.

The team's captain Discord ID is authoritative: whoever signs in with that Discord account is the captain, even if
somebody claimed the team earlier through a link. A user never captains two teams of the same league."""
import uuid

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction

from .models import LeaguePlayer, LeagueTeam


def _discord_id(user):
    ident = getattr(user, "discord_identity", None) if user and user.is_authenticated else None
    return str(ident.discord_id) if ident else ""


def _captains_elsewhere(user, team):
    return LeagueTeam.objects.filter(league=team.league, captain=user).exclude(pk=team.pk).exists()


def apply_bot_identity(user):
    """Give a Discord user the game account the CQC bot confirmed, if they have none yet. Never overwrites a profile
    the user set up themselves and never takes IDs that another profile owns."""
    from arena.models import GameAccount
    from .models import BotIdentity
    did = _discord_id(user)
    ident = BotIdentity.objects.filter(discord_id=did).first() if did else None
    if not ident or GameAccount.objects.filter(user=user).exists():
        return False
    if GameAccount.objects.filter(game_id=ident.game_id, server_id=ident.server_id).exists():
        return False
    try:
        with transaction.atomic():
            GameAccount.objects.create(user=user, game_id=ident.game_id, server_id=ident.server_id, nickname=ident.nickname,
                                       lookup_provider="cqc-discord-bot", lookup_checked_at=ident.updated_at)
    except IntegrityError:
        return False
    BotIdentity.objects.filter(pk=ident.pk).update(applied_to=user)
    return True


def link_user(user):
    """Called on Discord sign-in and on visits to league pages: a Discord user gets their captain/player slots
    and the game account confirmed by the bot."""
    did = _discord_id(user)
    if not did:
        return 0
    apply_bot_identity(user)
    active = {"team__league__season__is_active": True}
    n = LeaguePlayer.objects.filter(discord_id=did, user=None, **active).update(user=user)
    for team in LeagueTeam.objects.filter(captain_discord_id=did, league__season__is_active=True).exclude(captain=user):
        if _captains_elsewhere(user, team):
            continue
        team.captain = user
        team.claim_token = uuid.uuid4()  # a link handed out earlier stops working
        team.save(update_fields=["captain", "claim_token"])
        n += 1
    return n


def link_all():
    from arena.models import DiscordIdentity
    n = 0
    for ident in DiscordIdentity.objects.select_related("user"):
        n += link_user(ident.user)
    return n


def claim_problem(user, team):
    """Why `user` cannot become captain of `team` through its claim link: (kind, text), or None when they can.
    kind "already" = they are already its captain. Checks in the order the person needs to hear about them."""
    if not team.league.season.is_active:
        return "inactive", "Сезон этой лиги не активен: ссылка больше не работает. Обратитесь к организатору."
    if team.captain_id == user.pk:
        return "already", f"Вы уже капитан команды «{team.name}»."
    elsewhere = LeagueTeam.objects.filter(league=team.league, captain=user).exclude(pk=team.pk).first()
    if elsewhere:
        return "elsewhere", f"Вы уже капитан команды «{elsewhere.name}» этой лиги. Капитаном двух команд лиги быть нельзя."
    if team.captain_id:
        return "taken", "У команды уже есть другой капитан. Обратитесь к организатору."
    did = _discord_id(user)
    if team.captain_discord_id and did and did != team.captain_discord_id:
        return "discord", "Капитан этой команды записан с другим Discord-аккаунтом. Обратитесь к организатору."
    return None


@transaction.atomic
def claim_captain(user, token):
    """A captain who signs in with Telegram uses the personal link from the organizer. The link works once."""
    team = LeagueTeam.objects.select_for_update().filter(claim_token=token, league__season__is_active=True).select_related("league__season").first()
    if not team:
        raise ValidationError("Ссылка недействительна или уже использована.")
    problem = claim_problem(user, team)
    if problem:
        raise ValidationError(problem[1])
    team.captain = user
    team.claim_token = uuid.uuid4()
    team.save(update_fields=["captain", "claim_token"])
    return team


def captain_teams(user):
    if not (user and user.is_authenticated):
        return LeagueTeam.objects.none()
    link_user(user)
    return LeagueTeam.objects.filter(captain=user, league__season__is_active=True).select_related("league", "league__season")
