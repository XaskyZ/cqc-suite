# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
"""Delete a team from the organizer console (superuser only).

Simple case: the team is not in the bracket and no fee has payment history - the team, its players and their
untouched fee rows are deleted.

Full delete (`force=True`, the owner's decision of 19.11.2026): also removes the team's payment history (fees,
cashier audits, review sessions, outbox rows) and its match reports, and detaches the team from bracket matches
(its slots keep the team's name as an archive label; scores, completion and the opponents' wins stay, so the bracket keeps working).

Either way a JSON copy of everything removed or changed is written to the admin journal (LogEntry, DELETION).
"""
from django.contrib.admin.models import DELETION, LogEntry
from django.contrib.admin.utils import NestedObjects
from django.contrib.contenttypes.models import ContentType
from django.core import serializers
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Q

from .models import Match, MatchReport, Outbox, Participant, Payment, PaymentAudit, Team, TelegramReviewSession

ALLOWED_CASCADE = {"Team", "Participant", "Payment"}
DEFAULT_REASON = "Удалено организатором"


def _payment_has_history(payment):
    return bool(payment.status != Payment.Status.AWAITING or payment.bank_reference or payment.provider_payment_id
                or payment.submitted_at or payment.reviewed_at or payment.reviewed_by_id or payment.reviewed_by_telegram
                or payment.audits.exists() or payment.notifications.exists() or payment.telegram_sessions.exists())


def _team_matches(team):
    return Match.objects.filter(Q(team_a=team) | Q(team_b=team) | Q(winner=team))


def blockers(team):
    """Why a simple delete is impossible (empty list = simple delete). A full delete ignores these."""
    reasons = []
    if _team_matches(team).exists():
        reasons.append("Команда стоит в сетке матчей.")
    paid = [p for p in Payment.objects.filter(participant__team=team).select_related("participant") if _payment_has_history(p)]
    if paid:
        reasons.append("У команды есть платежи с историей (" + ", ".join(p.participant.nickname or str(p.pk) for p in paid[:5]) + ").")
    players = list(Participant.objects.filter(team=team))
    own = {("Team", team.pk)} | {("Participant", p.pk) for p in players}
    payments = list(Payment.objects.filter(participant__in=players))
    own |= {("Payment", p.pk) for p in payments}
    collector = NestedObjects(using="default")
    try:
        for group in (payments, players, [team]):  # collect() takes objects of one model at a time
            if group:
                collector.collect(group)
    except Exception:  # noqa: BLE001
        reasons.append("Связанные записи запрещают удаление.")
        return reasons
    foreign = [o for o in collector.protected if (type(o).__name__, o.pk) not in own]
    if foreign:
        reasons.append("Связанные записи: " + ", ".join(sorted({type(o).__name__ for o in foreign})) + ".")
    extra = sorted({model.__name__ for model in collector.data if model.__name__ not in ALLOWED_CASCADE})
    if extra:
        reasons.append("Вместе с командой удалились бы: " + ", ".join(extra) + ".")
    return reasons


def _raw_delete(queryset):
    """Append-only models refuse QuerySet.delete(); a full team delete removes their rows directly."""
    queryset._raw_delete(queryset.db)


@transaction.atomic
def delete_team(team_id, actor, reason="", force=False):
    if not (actor and actor.is_active and actor.is_superuser):
        raise PermissionDenied("Удалять команды может только суперпользователь.")
    team = Team.objects.select_for_update().get(pk=team_id)
    reason = (reason or "").strip()[:1000] or DEFAULT_REASON
    problems = blockers(team)
    if problems and not force:
        raise ValidationError(problems + ["Отметьте «Удалить вместе с оплатами и матчами», если команду нужно удалить полностью."])
    players = list(Participant.objects.select_for_update().filter(team=team))
    payments = list(Payment.objects.select_for_update().filter(participant__in=players))
    audits = list(PaymentAudit.objects.filter(payment__in=payments))
    outbox = list(Outbox.objects.filter(payment__in=payments))
    sessions = list(TelegramReviewSession.objects.filter(payment__in=payments))
    reports = list(MatchReport.objects.filter(team=team))
    matches = list(_team_matches(team).select_for_update())
    backup = serializers.serialize("json", [team, *players, *payments, *audits, *outbox, *sessions, *reports, *matches])
    LogEntry.objects.create(user_id=actor.pk, content_type_id=ContentType.objects.get_for_model(Team).pk, object_id=str(team.pk),
                            object_repr=team.name[:200], action_flag=DELETION,
                            change_message=(f"{'Полное удаление' if problems else 'Удаление'} команды: {reason}\n"
                                            f"Копия: {backup}"))
    if problems:
        # the slot keeps the team's name as archive information
        Match.objects.filter(team_a=team).update(team_a=None, team_a_name=team.name[:100])
        Match.objects.filter(team_b=team).update(team_b=None, team_b_name=team.name[:100])
        Match.objects.filter(winner=team).update(winner=None, winner_name=team.name[:100])
        for model, rows in ((MatchReport, reports), (PaymentAudit, audits), (Outbox, outbox), (TelegramReviewSession, sessions)):
            if rows:
                _raw_delete(model.objects.filter(pk__in=[r.pk for r in rows]))
    for payment in payments:
        payment.delete()
    for player in players:
        player.delete()
    name = team.name
    team.delete()
    return name
