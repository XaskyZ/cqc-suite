# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
"""Verified sign-in identity of a site user: Telegram or Discord (either one is enough)."""
from .models import DiscordIdentity, TelegramIdentity


def is_verified(user):
    if not (user and user.is_authenticated and user.is_active):
        return False
    return (TelegramIdentity.objects.filter(user_id=user.pk).exists()
            or DiscordIdentity.objects.filter(user_id=user.pk).exists())


def verified_ids(user_ids):
    """Subset of user ids that have Telegram or Discord linked."""
    ids = [i for i in user_ids if i]
    if not ids:
        return set()
    return (set(TelegramIdentity.objects.filter(user_id__in=ids).values_list("user_id", flat=True))
            | set(DiscordIdentity.objects.filter(user_id__in=ids).values_list("user_id", flat=True)))
