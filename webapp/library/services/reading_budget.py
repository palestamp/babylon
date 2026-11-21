"""Reading budget: reading earns book money, paid out unpredictably.

Every finished read since `READING_BUDGET_START` earns
pages x READING_BUDGET_CENTS_PER_PAGE x a hidden factor in [0.5, 1.5) (mean 1).
The credit waits in a hidden pot; on random paydays (about one day in seven) a
random 30-100% of the pot moves to the balance. Both draws are HMACs of a secret
seed and a stable key, so the history is reproducible and never reshuffles, but
can't be predicted without the seed. Expected payout is pages x rate, so it is
fair over many books. Purchases since the start are subtracted from the balance,
sales are added back.

Nothing is stored: the budget is recomputed from reviews, works and books.
The pot (earned but not yet released) is deliberately not exposed, since it
would reveal each read's factor.
"""

from __future__ import annotations

import hashlib
import hmac
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta

from django.conf import settings

from .book_lifecycle import BookLifecycle
from .library_stats import FinishedRead

FACTOR_MIN = 0.5
FACTOR_SPAN = 1.0  # factor is uniform in [FACTOR_MIN, FACTOR_MIN + FACTOR_SPAN)
PAYDAY_PROBABILITY = 1 / 7
RELEASE_MIN = 0.3  # a payday releases a share of the pot in [RELEASE_MIN, 1)


@dataclass(frozen=True)
class ReadingBudget:
    """All amounts in cents."""

    balance: int  # initial + released - spent + refunded; may be negative
    released: int  # credit paid out so far
    spent: int  # purchases since the start
    refunded: int  # sales since the start
    pending_reads: int  # reads since the last payday (none released yet)
    last_payday: date | None
    last_release: int  # what the last payday paid out

    @property
    def balance_euros(self) -> float:
        return self.balance / 100

    @property
    def last_release_euros(self) -> float:
        return self.last_release / 100


def _draw(seed: str, key: str) -> float:
    """A deterministic number in [0, 1) from the seed and a key."""
    digest = hmac.new(seed.encode(), key.encode(), hashlib.sha256).digest()
    return int.from_bytes(digest[:8], "big") / 2**64


def read_factor(seed: str, read: FinishedRead) -> float:
    return FACTOR_MIN + FACTOR_SPAN * _draw(seed, f"read:{read.key}")


def compute_reading_budget(
    lifecycles: list[BookLifecycle],
    reads: list[FinishedRead],
    today: date | None = None,
) -> ReadingBudget | None:
    """The current budget, or None when READING_BUDGET_START isn't set."""
    if not settings.READING_BUDGET_START:
        return None
    start = date.fromisoformat(settings.READING_BUDGET_START)
    today = today or date.today()
    seed: str = settings.READING_BUDGET_SEED
    rate: float = settings.READING_BUDGET_CENTS_PER_PAGE

    credits: dict[date, list[float]] = defaultdict(list)
    for read in reads:
        if start <= read.day <= today:
            credits[read.day].append(read.pages * rate * read_factor(seed, read))

    pot = 0.0
    released = 0.0
    last_payday: date | None = None
    last_release = 0.0
    reads_since_payday = 0
    for offset in range((today - start).days + 1):
        day = start + timedelta(days=offset)
        pot += sum(credits.get(day, ()))
        reads_since_payday += len(credits.get(day, ()))
        if pot > 0 and _draw(seed, f"day:{day.isoformat()}") < PAYDAY_PROBABILITY:
            share = RELEASE_MIN + (1 - RELEASE_MIN) * _draw(seed, f"release:{day.isoformat()}")
            last_release = pot * share
            pot -= last_release
            released += last_release
            last_payday = day
            reads_since_payday = 0

    spent = sum(book.purchase_price or 0 for book in lifecycles if start <= book.purchased <= today)
    refunded = sum(book.sale_price or 0 for book in lifecycles if book.sold is not None and start <= book.sold <= today)
    released_cents = round(released)
    return ReadingBudget(
        balance=settings.READING_BUDGET_INITIAL + released_cents - spent + refunded,
        released=released_cents,
        spent=spent,
        refunded=refunded,
        pending_reads=reads_since_payday,
        last_payday=last_payday,
        last_release=round(last_release),
    )
