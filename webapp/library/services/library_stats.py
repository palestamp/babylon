from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
import typing as t

from django.db.models import Count, Exists, Min, OuterRef, Sum
from django.db.models.functions import ExtractYear

from ..models import Book, Review

# How far back to look when estimating the *current* reading pace for
# get_completion_projection(). Older reads still count towards read_count /
# history, just not towards the trend line.
PROJECTION_WINDOW_DAYS = 365


@dataclass
class LibrarySummary:
    total_cost: float
    size: int
    read_count: int
    read_percent_books: float
    total_pages: int
    read_pages: int
    read_percent_pages: float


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

    return LibrarySummary(
        total_cost=total_cost,
        size=size,
        read_count=read_count,
        read_percent_books=read_percent_books,
        total_pages=total_pages,
        read_pages=read_pages,
        read_percent_pages=read_percent_pages,
    )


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

    first_date = recent_dates[0]
    xs = [(d - first_date).days for d in recent_dates]
    ys = list(range(1, len(recent_dates) + 1))

    n = len(recent_dates)
    sum_x = sum(xs)
    sum_y = sum(ys)
    sum_xy = sum(x * y for x, y in zip(xs, ys))
    sum_xx = sum(x * x for x in xs)

    denom = n * sum_xx - sum_x * sum_x
    if denom == 0:
        return result

    slope_per_day = (n * sum_xy - sum_x * sum_y) / denom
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
