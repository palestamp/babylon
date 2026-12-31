"""Who changed what in the two calendars (`services/agreement.py`): every row of its table."""

from dataclasses import replace
from datetime import timedelta

from django.test import SimpleTestCase

from planner.services.agreement import PATIENCE, Do, Known, Wanted, arrived, decide

from .helpers import NOW, intervals

A, B, C = intervals("8 10:00-11:00, 9 10:00-11:00, 10 10:00-11:00")
SOON = NOW - timedelta(minutes=1)
LONG_AGO = NOW - PATIENCE - timedelta(minutes=1)
BOTH = Known(agreed=A, seen=A)


class DecideTests(SimpleTestCase):
    def test_every_case(self) -> None:
        sent = replace(BOTH, sent=B, sent_at=SOON)
        late = replace(sent, sent_at=LONG_AGO)
        moved = replace(BOTH, seen=C, changed=NOW)
        past = (NOW - timedelta(hours=3), NOW - timedelta(hours=2))
        begun = (NOW - timedelta(minutes=30), NOW + timedelta(minutes=30))
        cases: dict[str, tuple[Known | None, Wanted | None, Do, object]] = {
            "new": (None, Wanted(A), Do.SEND, A),
            "new, but far away": (None, Wanted(A, near=False), Do.NOTHING, None),
            "new, but begun": (None, Wanted(begun), Do.NOTHING, None),
            "both the same": (BOTH, Wanted(A), Do.NOTHING, None),
            "moved here": (BOTH, Wanted(B), Do.SEND, B),
            "moved here, far away": (BOTH, Wanted(B, near=False), Do.SEND, B),
            "renamed": (BOTH, Wanted(A, new_text=True), Do.SEND, A),
            "moved there": (moved, Wanted(A), Do.FOLLOW, C),
            "moved there, planned anew here": (moved, Wanted(B), Do.FOLLOW, C),
            "moved there, pinned here before": (moved, Wanted(B, placed_at=SOON), Do.FOLLOW, C),
            "moved there, pinned here after": (moved, Wanted(B, NOW + timedelta(minutes=1)), Do.SEND, B),
            "moved to the same place": (moved, Wanted(C), Do.FOLLOW, C),
            "under way": (sent, Wanted(B), Do.WAIT, None),
            "under way, moved here again": (sent, Wanted(C), Do.WAIT, None),
            "under way too long: the same again": (late, Wanted(C), Do.SEND, B),
            "under way, moved there": (replace(sent, seen=C), Wanted(B), Do.FOLLOW, C),
            "arrived": (replace(sent, seen=B), Wanted(B), Do.NOTHING, None),
            "arrived, moved here since": (replace(sent, seen=B), Wanted(C), Do.SEND, C),
            "new and under way": (Known(sent=A, sent_at=SOON), Wanted(A), Do.WAIT, None),
            "not wanted any more": (BOTH, None, Do.REMOVE, None),
            "not wanted, and over": (Known(agreed=past, seen=past), None, Do.NOTHING, None),
            "not wanted, but under way": (sent, None, Do.WAIT, None),
            "missed: planned later": (Known(agreed=past, seen=past), Wanted(A), Do.SEND, A),
            "going on: left alone": (Known(agreed=begun, seen=begun), Wanted(A), Do.NOTHING, None),
            "going on, moved there": (Known(agreed=begun, seen=C), Wanted(begun), Do.FOLLOW, C),
            "not listed": (Known(agreed=A, unsure=True), Wanted(A), Do.WAIT, None),
            "deleted": (Known(agreed=A, gone=True), Wanted(A), Do.DELETED, A),
            "deleted before Google had it": (Known(sent=A, sent_at=SOON, gone=True), Wanted(A), Do.DELETED, A),
            "deleted when it was over": (Known(agreed=past, gone=True), Wanted(A), Do.FORGET, None),
            "deleted, not wanted": (Known(agreed=A, gone=True), None, Do.FORGET, None),
            "removed, still listed": (replace(BOTH, removed_at=SOON), None, Do.WAIT, None),
            "removed long ago, still listed": (replace(BOTH, removed_at=LONG_AGO), None, Do.REMOVE, None),
            "removed": (Known(agreed=A, removed_at=SOON), None, Do.FORGET, None),
        }
        for name, (known, wanted, do, span) in cases.items():
            with self.subTest(name):
                answer = decide(known, wanted, NOW)
                self.assertEqual((answer.do, answer.span), (do, span))

    def test_new_text_has_arrived_when_the_laptop_says_so(self) -> None:
        sent = replace(BOTH, sent=A, sent_at=SOON)
        self.assertEqual(arrived(sent), sent)
        self.assertIsNone(arrived(replace(sent, written=True)).sent)
