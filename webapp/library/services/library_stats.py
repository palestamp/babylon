from __future__ import annotations

from dataclasses import dataclass, field
from bisect import bisect_right
from datetime import date, timedelta
from statistics import median
import typing as t

from django.db.models import Avg, Count, Exists, Min, OuterRef, Sum
from django.db.models.functions import ExtractYear

from ..models import Book, Review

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


@dataclass
class CompletionProjection:
    size: int
    read_count: int
    rate_per_year: float
    projected_date: t.Optional[date]
    history: list[dict] = field(default_factory=list)
    projection: list[dict] = field(default_factory=list)


def get_yearly_reading_stats() -> list[dict]:
    """Books and pages read per year, counted from reviews of owned books.

    Every review contributes one "read" in the year of its date_read, so a
    book read more than once counts (and contributes its pages) each time.
    """
    rows = (
        Review.objects.filter(book__purchase_date__isnull=False)
        .annotate(year=ExtractYear("date_read"))
        .values("year")
        .annotate(books=Count("id"), pages=Sum("book__number_of_pages"))
        .order_by("year")
    )
    return [
        {
            "year": row["year"],
            "books": row["books"],
            "pages": row["pages"] or 0,
        }
        for row in rows
    ]


def get_yearly_purchase_stats() -> list[dict]:
    """Books bought per year, counted from the purchase_date of owned books."""
    rows = (
        Book.objects.filter(purchase_date__isnull=False)
        .annotate(year=ExtractYear("purchase_date"))
        .values("year")
        .annotate(books=Count("id"))
        .order_by("year")
    )
    return [{"year": row["year"], "books": row["books"]} for row in rows]


def get_library_summary() -> LibrarySummary:
    """Current-state numbers for the owned part of the library."""
    owned_books = Book.objects.filter(purchase_date__isnull=False)

    totals = owned_books.aggregate(
        total_cost=Sum("purchase_price"),
        size=Count("id"),
        total_pages=Sum("number_of_pages"),
    )
    size = totals["size"] or 0
    total_cost = (totals["total_cost"] or 0) / 100.0
    total_pages = totals["total_pages"] or 0

    read_books = owned_books.annotate(
        has_review=Exists(Review.objects.filter(book_id=OuterRef("pk")))
    ).filter(has_review=True)

    read_totals = read_books.aggregate(
        read_count=Count("id"),
        read_pages=Sum("number_of_pages"),
    )
    read_count = read_totals["read_count"] or 0
    read_pages = read_totals["read_pages"] or 0

    read_percent_books = (read_count / size * 100) if size else 0.0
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

    purchase_dates = sorted(
        Book.objects.filter(purchase_date__isnull=False).values_list(
            "purchase_date", flat=True
        )
    )
    first_reads: list[date] = sorted(
        Review.objects.filter(book__purchase_date__isnull=False)
        .values("book_id")
        .annotate(first_read=Min("date_read"))
        .values_list("first_read", flat=True)
    )
    if not first_reads:
        return []

    checkpoints = [d for d in _month_ends(first_reads[0], today) if d < today]
    checkpoints.append(today)

    def finish_at(base: date, remaining: int, books_per_year: float) -> str:
        days = round(remaining / books_per_year * 365.25)
        return (base + timedelta(days=days)).isoformat()

    history = []
    for cp in checkpoints:
        size = bisect_right(purchase_dates, cp)
        read_dates = first_reads[: bisect_right(first_reads, cp)]
        remaining = size - len(read_dates)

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
    size = Book.objects.filter(purchase_date__isnull=False).count()

    first_read_dates: list[date] = sorted(
        Review.objects.filter(book__purchase_date__isnull=False)
        .values("book_id")
        .annotate(first_read=Min("date_read"))
        .values_list("first_read", flat=True)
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
    remaining = size - read_count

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
        {"date": projected_date.strftime("%Y-%m-%d"), "count": size},
    ]
    return result


def _first_reads_of_owned_books() -> dict[int, date]:
    """book_id -> date of the first review, for owned books only."""
    return dict(
        Review.objects.filter(book__purchase_date__isnull=False)
        .values("book_id")
        .annotate(first_read=Min("date_read"))
        .values_list("book_id", "first_read")
    )


def _days_on_shelf() -> list[tuple[date, int]]:
    """(first_read, days from purchase to first read) per owned, read book.

    Books first read before their purchase date are left out.
    """
    first_reads = _first_reads_of_owned_books()
    purchases = dict(
        Book.objects.filter(pk__in=first_reads, purchase_date__isnull=False).values_list(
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


def get_yearly_shelf_time_stats() -> list[dict]:
    """Median days on shelf before the first read, by year of that first read."""
    by_year: dict[int, list[int]] = {}
    for first_read, days in _days_on_shelf():
        by_year.setdefault(first_read.year, []).append(days)
    return [
        {"year": year, "median_days": round(median(days)), "books": len(days)}
        for year, days in sorted(by_year.items())
    ]


def get_longest_unread(limit: int = 5, today: t.Optional[date] = None) -> list[dict]:
    """Owned, never-read books that have waited the longest."""
    today = today or date.today()
    books = (
        Book.objects.filter(purchase_date__isnull=False)
        .exclude(reviews__isnull=False)
        .order_by("purchase_date", "pk")[:limit]
    )
    return [
        {"id": b.pk, "title": b.title, "days": (today - b.purchase_date).days}
        for b in books
    ]


def get_rating_distribution() -> list[dict]:
    """Number of reviews per rating (1-5); unrated reviews are ignored."""
    counts = {
        row["rating"]: row["count"]
        for row in Review.objects.filter(rating__isnull=False)
        .values("rating")
        .annotate(count=Count("id"))
    }
    return [{"rating": r, "count": counts.get(r, 0)} for r in range(1, 6)]


def get_yearly_average_rating() -> list[dict]:
    """Average rating of reviews by the year they were read."""
    rows = (
        Review.objects.filter(rating__isnull=False)
        .annotate(year=ExtractYear("date_read"))
        .values("year")
        .annotate(average=Avg("rating"), reviews=Count("id"))
        .order_by("year")
    )
    return [
        {"year": r["year"], "average": round(r["average"], 2), "reviews": r["reviews"]}
        for r in rows
    ]


def get_monthly_backlog_flow(start_year: int) -> list[dict]:
    """Per month from start_year: books bought, books first read, and the net.

    A positive net means the unread pile grew that month.
    """
    flow: dict[str, dict] = {}

    def bucket(d: date) -> t.Optional[dict]:
        if d.year < start_year:
            return None
        key = d.strftime("%Y-%m")
        return flow.setdefault(key, {"month": key, "bought": 0, "read": 0})

    for purchased in Book.objects.filter(purchase_date__isnull=False).values_list(
        "purchase_date", flat=True
    ):
        if (b := bucket(purchased)) is not None:
            b["bought"] += 1
    for first_read in _first_reads_of_owned_books().values():
        if (b := bucket(first_read)) is not None:
            b["read"] += 1

    result = []
    for key in sorted(flow):
        row = flow[key]
        row["net"] = row["bought"] - row["read"]
        row["month"] = f"{key}-01"
        result.append(row)
    return result


def _read_unread_breakdown(field: str, limit: t.Optional[int] = None) -> list[dict]:
    """Owned books grouped by `field`, split into Read / Unread.

    Ordered by group size (biggest first); `limit` keeps only the top groups.
    """
    rows = (
        Book.objects.filter(purchase_date__isnull=False)
        .annotate(has_review=Exists(Review.objects.filter(book_id=OuterRef("pk"))))
        .values(field, "has_review")
        .annotate(count=Count("id"))
    )
    totals: dict[str, int] = {}
    parts: list[dict] = []
    for row in rows:
        label = row[field] or "unknown"
        totals[label] = totals.get(label, 0) + row["count"]
        parts.append(
            {
                "label": label,
                "status": "Read" if row["has_review"] else "Unread",
                "count": row["count"],
            }
        )
    ranked = sorted(totals, key=lambda k: (-totals[k], k))
    if limit is not None:
        ranked = ranked[:limit]
    order = {label: i for i, label in enumerate(ranked)}
    return sorted(
        (p for p in parts if p["label"] in order),
        key=lambda p: (order[p["label"]], p["status"]),
    )


def get_language_breakdown() -> list[dict]:
    """Owned books per language_code, split into read / unread."""
    return _read_unread_breakdown("language_code")


def get_top_authors(limit: int = 10) -> list[dict]:
    """Authors with the most owned books, split into read / unread."""
    return _read_unread_breakdown("author", limit)
