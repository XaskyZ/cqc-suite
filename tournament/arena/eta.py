# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
"""Approximate start times, recomputed on every page view from what has actually happened.

A match cannot start before both matches that feed it (winner or loser) are over. Finished matches
count from their real end; a running or overdue match is assumed to end no earlier than its usual
length from now. The organizer's time is kept while the feeders fit before it; otherwise the page
shows an estimate marked «≈». Nothing is stored: scheduled_at stays the organizer's decision.
"""
from datetime import timedelta

from django.utils import timezone

from .models import Match

GAME_MINUTES = 25   # one MLBB game with draft
BREAK_MINUTES = 10  # between games of the next match: lobby, ready check
HIDDEN = (Match.Resolution.BYE, Match.Resolution.EMPTY)


def duration(best_of):
    """Usual length of a series: BO1 ≈ 1 game, BO3 ≈ 2.5, BO5 ≈ 4."""
    best_of = best_of or 1
    games = (best_of + 1) / 2 + (best_of - 1) / 4
    return timedelta(minutes=round(GAME_MINUTES * games) + BREAK_MINUTES)


def _round_up(moment, step=5):
    moment = moment.replace(second=0, microsecond=0) + timedelta(minutes=step - 1)
    return moment - timedelta(minutes=moment.minute % step)


def estimate(matches, now=None):
    """{match pk: (start, approximate)} for every match; start is None when nothing is known."""
    now = now or timezone.now()
    by_id = {m.pk: m for m in matches}
    ends, result = {}, {}

    def end_of(match):
        if match.pk in ends:
            return ends[match.pk]
        ends[match.pk] = None  # guards against a malformed cycle
        if match.completed_at:
            end = match.completed_at
            start = match.started_at or match.scheduled_at
            result[match.pk] = (start, False)
        elif match.resolution in HIDDEN or (match.bracket == Match.Bracket.RESET and not match.active):
            result[match.pk] = (None, False)
            ends[match.pk] = None
            return None
        elif match.started_at:
            result[match.pk] = (match.started_at, False)
            end = max(now, match.started_at + duration(match.best_of))
        else:
            # a bye or an empty node is no constraint; a real feeder with no known time makes this one unknown too
            feeders = [f for f in (by_id.get(pk) for pk in (match.source_a_id, match.source_b_id)) if f and f.resolution not in HIDDEN]
            feeder_ends = [end_of(f) for f in feeders]
            ready = None if None in feeder_ends else max(feeder_ends, default=None)
            if None in feeder_ends and not match.scheduled_at:
                result[match.pk] = (None, False)
                ends[match.pk] = None
                return None
            if match.scheduled_at and (ready is None or ready <= match.scheduled_at):
                start, approximate = match.scheduled_at, False
            elif ready:
                start, approximate = _round_up(ready), True
            else:
                start, approximate = None, False
            result[match.pk] = (start, approximate)
            end = max(start, now) + duration(match.best_of) if start else None
        ends[match.pk] = end
        return end

    for match in sorted(matches, key=lambda m: m.pk):
        end_of(match)
    return result


def annotate(matches, all_matches=None):
    """Sets match.eta / match.eta_approx on the given objects (all_matches: the whole bracket)."""
    matches = list(matches)
    if not matches:
        return matches
    if all_matches is None:
        all_matches = list(Match.objects.filter(tournament_id=matches[0].tournament_id))
    times = estimate(all_matches)
    for match in matches:
        match.eta, match.eta_approx = times.get(match.pk, (match.scheduled_at, False))
    return matches
