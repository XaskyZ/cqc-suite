# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
from .models import GameAccount, TelegramIdentity, Tournament
from django.conf import settings
from .services import registration_errors

def tournament_context(request):
    from .telegram_auth import auth_available
    tournament = Tournament.objects.order_by('pk').first()
    telegram_account = TelegramIdentity.objects.filter(user=request.user).first() if request.user.is_authenticated else None
    game_account = GameAccount.objects.filter(user=request.user).first() if request.user.is_authenticated else None
    from .rules import has_accepted
    rules_accepted = bool(tournament and has_accepted(tournament, request.user))
    from .roles import can_manage_matches
    manages_matches = can_manage_matches(request.user)
    # store operators are not tournament staff: they get their own link to the store desk
    from store.services import is_store_admin
    store_desk = bool(request.user.is_authenticated and not request.user.is_staff and not manages_matches and is_store_admin(request.user))
    return {'can_manage_matches': manages_matches, 'store_desk': store_desk, 'store_nav': lambda: _store_nav(request.user), 'tournament': tournament, 'rules_accepted': rules_accepted, 'demo_mode': settings.DEMO_MODE, 'registration_ready': bool(tournament and not registration_errors(tournament)), 'telegram_auth_available': auth_available(), 'telegram_account': telegram_account, 'telegram_linked': bool(telegram_account), 'game_account': game_account, **_discord(request), 'account_verified': bool(telegram_account or _discord(request)['discord_account'])}


def _discord(request):
    from .discord_auth import available
    from .models import DiscordIdentity
    account = DiscordIdentity.objects.filter(user=request.user).first() if request.user.is_authenticated else None
    return {"discord_auth_available": available(), "discord_account": account}


def _store_nav(user):
    """Navigation hint only: is the shop open to this visitor? Lazy (called by the template), read-only."""
    from store.models import StoreSettings
    from store.services import is_store_admin
    if is_store_admin(user):
        return True
    return StoreSettings.objects.filter(pk=1, public_enabled=True).exists()
