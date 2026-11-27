# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
from datetime import datetime, timedelta, timezone as dt_timezone
from types import SimpleNamespace

from django.test import SimpleTestCase

from arena.eta import duration, estimate

T0 = datetime(2026, 11, 15, 15, 0, tzinfo=dt_timezone.utc)


def m(pk, a=None, b=None, best_of=3, **kw):
    base = dict(pk=pk, source_a_id=a, source_b_id=b, best_of=best_of, scheduled_at=None, started_at=None,
                completed_at=None, resolution="", bracket="upper", active=True)
    base.update(kw)
    return SimpleNamespace(**base)


class EtaTests(SimpleTestCase):
    def test_chain_and_results_shift_later_matches(self):
        first = m(1, best_of=1, scheduled_at=T0)
        other = m(2, scheduled_at=T0)
        nxt = m(3, a=1, scheduled_at=T0 + timedelta(minutes=35))
        later = m(4, a=3, b=2)
        times = estimate([first, other, nxt, later], now=T0 - timedelta(hours=1))
        self.assertEqual(times[3], (T0 + timedelta(minutes=35), False))  # BO1 fits before the organizer's time
        self.assertTrue(times[4][1])
        self.assertEqual(times[4][0], T0 + timedelta(minutes=110))  # ends ≈ 16:47, shown rounded up
        first.completed_at = T0 + timedelta(minutes=50)  # the first game ran long
        times = estimate([first, other, nxt, later], now=T0 + timedelta(minutes=50))
        self.assertEqual(times[3], (T0 + timedelta(minutes=50), True))

    def test_byes_and_unknown_inputs(self):
        bye = m(1, resolution="bye", completed_at=T0 - timedelta(hours=5))
        lone = m(2)
        fed = m(3, a=1, b=2)
        times = estimate([bye, lone, fed], now=T0)
        self.assertEqual(times[1], (None, False))
        self.assertEqual(times[3], (None, False))
