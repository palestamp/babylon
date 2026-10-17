from __future__ import annotations

from dataclasses import dataclass, field
from bisect import bisect_right
from datetime import date, timedelta
from statistics import median
import typing as t

from django.db.models import Count, Exists, Min, OuterRef, QuerySet, Sum
from django.db.models.functions import ExtractYear

from ..models import Book, Review, Work
from ..ownership import owned_q, purchased_q
from .book_events import BookPurchaseEvent, BookReadEvent, BookSoldEvent, get_book_events

# How far back to look when estimating the *current* reading pace for
# get_completion_projection(). Older reads still count towards read_count /
# history, just not towards the trend line.
PROJECTION_WINDOW_DAYS = 365

# Bounds of the corridor drawn around the projected finish date: what it would
# be if you read this many books per year from then on.
CORRIDOR_SLOW_BOOKS_PER_YEAR = 10
CORRIDOR_FAST_BOOKS_PER_YEAR = 50


@dataclass
class LibrarySummary:
    total_cost: float
    size: int
    read_count: int
    read_percent_books: float
    total_pages: int
    read_pages: int
    read_percent_pages: float
    unread_value: float = 0.0
    sold_count: int = 0
    sale_proceeds: float = 0.0


@dataclass
class CompletionProjection:
    size: int
    read_count: int
    rate_per_year: float
    projected_date: t.Optional[date]
    history: list[dict] = field(default_factory=list)
    projection: list[dict] = field(default_factory=list)


def _unreviewed_read_works(owned_only: bool = False) -> QuerySet[Work]:
    """Read works of purchased books that have no review yet.

    Once a book is reviewed its full page count is counted through the
    review, so its works stop contributing pages. With `owned_only`, works of
    sold books are left out (for stats that describe the current shelf).
    """
    books = owned_q("book__") if owned_only else purchased_q("book__")
    return Work.objects.filter(books, read=True).exclude(Exists(Review.objects.filter(book_id=OuterRef("book_id"))))


@dataclass
class LibraryTimeline:
    """Cumulative series over time, one row per change, oldest first.

    purchases: books currently owned and the money tied up in them
    unread:    owned books still waiting to be read
    read:      reviews written (a re-read counts again)
    """

    purchases: list[dict] = field(default_factory=list)
    unread: list[dict] = field(default_factory=list)
    read: list[dict] = field(default_factory=list)


def get_library_timeline() -> LibraryTimeline:
    """Replay every purchase, read and sale in date order.

    Same-day order is purchase, then read, then sale, so a book read and
    sold on the same day still counts as read. A book leaves the unread pile
    once - by its first read or by being sold, whichever comes first.
    """
    books = (
        Book.objects.purchased()
        .filter(purchase_price__isnull=False)
        .prefetch_related("reviews")
    )
    events = [event for book in books for event in get_book_events(book)]
    order = {BookPurchaseEvent: 0, BookReadEvent: 1, BookSoldEvent: 2}
    events.sort(key=lambda event: (event.ts, order[type(event)]))

    timeline = LibraryTimeline()
    owned_count = unread_count = read_count = 0
    cost = 0.0
    resolved: set[int] = set()  # books that left the unread pile

    def leave_unread(book_id: int, day: str) -> None:
        nonlocal unread_count
        if book_id not in resolved:
            resolved.add(book_id)
            unread_count -= 1
            timeline.unread.append({"date": day, "count": unread_count})

    for event in events:
        day = event.ts.strftime("%Y-%m-%d")
        if isinstance(event, BookPurchaseEvent):
            owned_count += 1
            cost += event.purchase_price / 100.0
            timeline.purchases.append(
                {"date": day, "count": owned_count, "total_cost": cost}
            )
            unread_count += 1
            timeline.unread.append({"date": day, "count": unread_count})
        elif isinstance(event, BookReadEvent):
            read_count += 1
            timeline.read.append({"date": day, "count": read_count})
            leave_unread(event.book_id, day)
        elif isinstance(event, BookSoldEvent):
            owned_count -= 1
            cost -= (event.purchase_price or 0) / 100.0
            timeline.purchases.append(
                {"date": day, "count": owned_count, "total_cost": cost}
            )
            leave_unread(event.book_id, day)

    return timeline


def get_yearly_reading_stats() -> list[dict]:
    """Books and pages read per year, counted from reviews of purchased books.

    Every review contributes one "read" in the year of its date_read, so a
    book read more than once counts (and contributes its pages) each time.
    Pages of read works of not-yet-reviewed books are added to the year the
    work was read; works without a date_read are skipped here.
    """
    rows = (
        Review.objects.filter(purchased_q("book__"))
        .annotate(year=ExtractYear("date_read"))
        .values("year")
        .annotate(books=Count("id"), pages=Sum("book__number_of_pages"))
        .order_by("year")
    )
    by_year = {
        row["year"]: {
            "year": row["year"],
            "books": row["books"],
            "pages": row["pages"] or 0,
        }
        for row in rows
    }

    work_rows = (
        _unreviewed_read_works()
        .filter(date_read__isnull=False)
        .annotate(year=ExtractYear("date_read"))
        .values("year")
        .annotate(pages=Sum("number_of_pages"))
    )
    for row in work_rows:
        entry = by_year.setdefault(
            row["year"], {"year": row["year"], "books": 0, "pages": 0}
        )
        entry["pages"] += row["pages"] or 0

    return [by_year[year] for year in sorted(by_year)]


def get_yearly_purchase_stats() -> list[dict]:
    """Books bought per year, counted from the purchase_date of owned books."""
    rows = (
        Book.objects.purchased()
        .annotate(year=ExtractYear("purchase_date"))
        .values("year")
        .annotate(books=Count("id"))
        .order_by("year")
    )
    return [{"year": row["year"], "books": row["books"]} for row in rows]


def get_library_summary() -> LibrarySummary:
    """Current-state numbers for the owned part of the library.

    Sold books are no longer owned, so they leave size / pages / unread value,
    but they keep counting as read and their cost stays in total_cost (net of
    what they were sold for).
    """
    purchased_books = Book.objects.purchased()
    owned_books = Book.objects.owned()
    sold_books = Book.objects.sold().purchased()

    totals = owned_books.aggregate(
        size=Count("id"),
        total_pages=Sum("number_of_pages"),
    )
    size = totals["size"] or 0
    total_pages = totals["total_pages"] or 0

    spent_cents = purchased_books.aggregate(v=Sum("purchase_price"))["v"] or 0
    sold_totals = sold_books.aggregate(count=Count("id"), proceeds=Sum("sale_price"))
    sale_cents = sold_totals["proceeds"] or 0
    total_cost = (spent_cents - sale_cents) / 100.0

    has_review = Exists(Review.objects.filter(book_id=OuterRef("pk")))
    read_count = (
        purchased_books.annotate(has_review=has_review).filter(has_review=True).count()
    )

    owned_read = owned_books.annotate(has_review=has_review).filter(has_review=True)
    owned_read_totals = owned_read.aggregate(
        count=Count("id"),
        read_pages=Sum("number_of_pages"),
    )
    read_pages = (owned_read_totals["read_pages"] or 0) + (
        _unreviewed_read_works(owned_only=True).aggregate(p=Sum("number_of_pages"))["p"] or 0
    )

    read_percent_books = ((owned_read_totals["count"] or 0) / size * 100) if size else 0.0
    read_percent_pages = (read_pages / total_pages * 100) if total_pages else 0.0

    unread_cents = (
        owned_books.exclude(reviews__isnull=False).aggregate(v=Sum("purchase_price"))["v"]
        or 0
    )

    return LibrarySummary(
        unread_value=unread_cents / 100.0,
        total_cost=total_cost,
        size=size,
        read_count=read_count,
        read_percent_books=read_percent_books,
        total_pages=total_pages,
        read_pages=read_pages,
        read_percent_pages=read_percent_pages,
        sold_count=sold_totals["count"] or 0,
        sale_proceeds=sale_cents / 100.0,
    )


def _fit_slope_per_day(dates: list[date]) -> t.Optional[float]:
    """Least-squares books-per-day slope through sorted first-read dates.

    Returns None when there aren't enough points (or all share one day) to
    fit a line.
    """
    n = len(dates)
    if n < 2:
        return None

    first_date = dates[0]
    xs = [(d - first_date).days for d in dates]
    ys = list(range(1, n + 1))

    sum_x = sum(xs)
    sum_y = sum(ys)
    sum_xy = sum(x * y for x, y in zip(xs, ys))
    sum_xx = sum(x * x for x in xs)

    denom = n * sum_xx - sum_x * sum_x
    if denom == 0:
        return None
    return (n * sum_xy - sum_x * sum_y) / denom


def _month_ends(start: date, end: date) -> list[date]:
    """Last day of every month from start's month through end's month."""
    result = []
    year, month = start.year, start.month
    while (year, month) <= (end.year, end.month):
        nxt = date(year + month // 12, month % 12 + 1, 1)
        result.append(nxt - timedelta(days=1))
        year, month = nxt.year, nxt.month
    return result


def get_projected_finish_history(
    today: t.Optional[date] = None,
) -> list[dict]:
    """How the projected finish date has moved over the library's history.

    For every month-end (and today) since the first read, applies the same
    method as get_completion_projection() using only what was known then:
    books purchased by that date, books first-read by that date, and the
    trend fitted over the preceding PROJECTION_WINDOW_DAYS. Months with no
    usable trend (too few recent reads, or a stalled pace) have a null
    `projected` but still carry the `slow`/`fast` corridor bounds.
    """
    today = today or date.today()

    first_read_by_book = _first_reads_of_purchased_books()
    first_reads: list[date] = sorted(first_read_by_book.values())
    if not first_reads:
        return []

    # (purchase_date, sale_date, first_read) per purchased book.
    books = [
        (purchased, sold, first_read_by_book.get(pk))
        for pk, purchased, sold in Book.objects.purchased().values_list("pk", "purchase_date", "sale_date")
    ]

    checkpoints = [d for d in _month_ends(first_reads[0], today) if d < today]
    checkpoints.append(today)

    def finish_at(base: date, remaining: int, books_per_year: float) -> str:
        days = round(remaining / books_per_year * 365.25)
        return (base + timedelta(days=days)).isoformat()

    history = []
    for cp in checkpoints:
        read_dates = first_reads[: bisect_right(first_reads, cp)]
        # Unread books still on the shelf at the checkpoint.
        remaining = sum(
            1
            for purchased, sold, first_read in books
            if purchased <= cp
            and (sold is None or sold > cp)
            and (first_read is None or first_read > cp)
        )

        if remaining <= 0:
            done = cp.isoformat()
            history.append(
                {"date": done, "projected": done, "slow": done, "fast": done}
            )
            continue

        point: dict = {
            "date": cp.isoformat(),
            "projected": None,
            "rate": None,
            "slow": finish_at(
                read_dates[-1], remaining, CORRIDOR_SLOW_BOOKS_PER_YEAR
            ),
            "fast": finish_at(
                read_dates[-1], remaining, CORRIDOR_FAST_BOOKS_PER_YEAR
            ),
        }

        window_start = cp - timedelta(days=PROJECTION_WINDOW_DAYS)
        recent = [d for d in read_dates if d >= window_start]
        slope = _fit_slope_per_day(recent)
        if slope is not None:
            point["rate"] = round(slope * 365.25, 1)
        if slope is not None and slope > 0:
            projected = read_dates[-1] + timedelta(days=round(remaining / slope))
            point["projected"] = projected.isoformat()
        history.append(point)

    return history


def get_completion_projection(today: t.Optional[date] = None) -> CompletionProjection:
    """Project when the whole (currently owned) library will have been read.

    Tracks, for each owned book, the date it was *first* read (so re-reads
    don't matter here) to build the cumulative-distinct-books-read-over-time
    series shown in the chart's history. The reading *rate* used to
    extrapolate forward, though, only looks at first-reads from the last
    `PROJECTION_WINDOW_DAYS` (a year) - fitting a straight line (least
    squares) through just that recent window, so the projection reflects
    the current pace rather than being dragged down (or up) by the whole
    history. Future purchases are not accounted for, matching "at its
    current size" literally.
    """
    today = today or date.today()
    owned_books = Book.objects.owned()
    size = owned_books.count()
    # Unread books still on the shelf; sold books can't be read any more.
    remaining = owned_books.exclude(reviews__isnull=False).count()

    first_read_dates: list[date] = sorted(
        _first_reads_of_purchased_books().values()
    )
    read_count = len(first_read_dates)

    history = [
        {"date": d.strftime("%Y-%m-%d"), "count": i}
        for i, d in enumerate(first_read_dates, start=1)
    ]

    result = CompletionProjection(
        size=size,
        read_count=read_count,
        rate_per_year=0.0,
        projected_date=None,
        history=history,
    )

    if size == 0 or read_count == 0:
        return result

    last_date = first_read_dates[-1]

    # Already read everything currently owned - no need to extrapolate.
    if remaining <= 0:
        result.projected_date = last_date
        return result

    # Estimate the current pace from first-reads in the last year only.
    window_start = today - timedelta(days=PROJECTION_WINDOW_DAYS)
    recent_dates = [d for d in first_read_dates if d >= window_start]

    # Need at least two recent points to fit a trend line.
    if len(recent_dates) < 2:
        return result

    slope_per_day = _fit_slope_per_day(recent_dates)
    if slope_per_day is None:
        return result
    result.rate_per_year = slope_per_day * 365.25

    if slope_per_day <= 0:
        # Reading has stalled (or is going backwards) - can't project.
        return result

    days_needed = remaining / slope_per_day
    projected_date = last_date + timedelta(days=round(days_needed))

    result.projected_date = projected_date
    result.projection = [
        {"date": last_date.strftime("%Y-%m-%d"), "count": read_count},
        {"date": projected_date.strftime("%Y-%m-%d"), "count": read_count + remaining},
    ]
    return result


def _first_reads_of_purchased_books() -> dict[int, date]:
    """book_id -> date of the first review, for every purchased book (sold or not)."""
    return dict(
        Review.objects.filter(purchased_q("book__"))
        .values("book_id")
        .annotate(first_read=Min("date_read"))
        .values_list("book_id", "first_read")
    )


def _days_on_shelf() -> list[tuple[date, int]]:
    """(first_read, days from purchase to first read) per owned, read book.

    Books first read before their purchase date are left out.
    """
    first_reads = _first_reads_of_purchased_books()
    purchases = dict(
        Book.objects.purchased().filter(pk__in=first_reads).values_list(
            "pk", "purchase_date"
        )
    )
    rows = []
    for book_id, first_read in first_reads.items():
        days = (first_read - purchases[book_id]).days
        if days >= 0:
            rows.append((first_read, days))
    return rows


def get_median_shelf_days() -> t.Optional[int]:
    """Median days between buying a book and first reading it."""
    days = [d for _, d in _days_on_shelf()]
    return round(median(days)) if days else None










def get_monthly_backlog_flow(start_year: int) -> list[dict]:
    """Per month from start_year: books bought, first read, sold unread, and the net.

    A positive net means the unread pile grew that month.
    """
    flow: dict[str, dict] = {}

    def bucket(d: date) -> t.Optional[dict]:
        if d.year < start_year:
            return None
        key = d.strftime("%Y-%m")
        return flow.setdefault(
            key, {"month": key, "bought": 0, "read": 0, "sold": 0}
        )

    first_reads = _first_reads_of_purchased_books()
    for pk, purchased, sold in Book.objects.purchased().values_list(
        "pk", "purchase_date", "sale_date"
    ):
        if (b := bucket(purchased)) is not None:
            b["bought"] += 1
        # A book leaves the backlog once: by being read, or by being sold
        # unread (a read after the sale no longer touches the backlog).
        first_read = first_reads.get(pk)
        left_by_sale = sold is not None and (first_read is None or first_read > sold)
        if left_by_sale:
            if (b := bucket(sold)) is not None:
                b["sold"] += 1
        elif first_read is not None:
            if (b := bucket(first_read)) is not None:
                b["read"] += 1

    result = []
    for key in sorted(flow):
        row = flow[key]
        row["net"] = row["bought"] - row["read"] - row["sold"]
        row["month"] = f"{key}-01"
        result.append(row)
    return result
