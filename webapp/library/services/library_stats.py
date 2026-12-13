from __future__ import annotations

import typing as t
from bisect import bisect_right
from collections import Counter, defaultdict
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, timedelta
from statistics import median

from django.db.models import Exists, OuterRef, QuerySet, Sum
from django.db.models.functions import ExtractYear

from ..models import Review, WorkRead
from ..ownership import owned_q, purchased_q
from .book_lifecycle import BookLifecycle, load_lifecycles

# How far back to look when estimating the *current* reading pace for
# get_completion_projection(). Older reads still count towards read_count /
# history, just not towards the trend line.
PROJECTION_WINDOW_DAYS = 365

# Bounds of the corridor drawn around the projected finish date: what it would
# be if you read this many books per year from then on.
CORRIDOR_SLOW_BOOKS_PER_YEAR = 10
CORRIDOR_FAST_BOOKS_PER_YEAR = 50

# Slowest reading pace assumed when spreading a finished book's pages over the
# days before it was finished (see get_monthly_pages_read()).
MIN_PAGES_PER_DAY = 20


class CountPoint(t.TypedDict):
    date: str
    count: int


class PurchasePoint(CountPoint):
    total_cost: float


class FinishHistoryPoint(t.TypedDict):
    date: str
    projected: str | None
    slow: str
    fast: str
    rate: t.NotRequired[float | None]


class MonthlySpendRow(t.TypedDict):
    month: str
    spend: float


class YearlyReadingRow(t.TypedDict):
    year: int
    books: int
    pages: int
    book_ids: list[int]
    all_books: int
    all_pages: int
    all_book_ids: list[int]


class PagesItem(t.TypedDict):
    id: int
    title: str
    pages: int


class MonthlyPagesRow(t.TypedDict):
    month: str
    year: int
    month_num: int
    pages: int
    books: int
    items: list[PagesItem]


class DailyPagesRow(t.TypedDict):
    date: str
    week: str
    weekday: int
    pages: int
    items: list[PagesItem]


class YearlyPurchaseRow(t.TypedDict):
    year: int
    books: int
    book_ids: list[int]
    sold: int
    sold_book_ids: list[int]


class BacklogFlowRow(t.TypedDict):
    month: str
    bought: int
    read: int
    sold: int
    book_ids: list[int]
    net: int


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
    projected_date: date | None
    history: list[CountPoint] = field(default_factory=list)
    projection: list[CountPoint] = field(default_factory=list)


def _unreviewed_read_works(reader: int | None, owned_only: bool = False, any_book: bool = False) -> QuerySet[WorkRead]:
    """`reader`'s reads of works of purchased books they have not reviewed yet (`WorkRead` rows).

    Once a book is reviewed its full page count is counted through the
    review, so its works stop contributing pages. With `owned_only`, works of
    sold books are left out (for stats that describe the current shelf); with
    `any_book`, works of books that were never purchased count too.
    """
    reads = WorkRead.objects.of(reader)
    if not any_book:
        reads = reads.filter(owned_q("work__book__") if owned_only else purchased_q("work__book__"))
    return reads.exclude(Exists(Review.objects.of(reader).filter(book_id=OuterRef("work__book_id"))))


@dataclass
class LibraryTimeline:
    """Cumulative series over time, one row per change, oldest first.

    purchases: books currently owned and the money tied up in them
    unread:    owned books still waiting to be read
    read:      reviews written (a re-read counts again)
    """

    purchases: list[PurchasePoint] = field(default_factory=list)
    unread: list[CountPoint] = field(default_factory=list)
    read: list[CountPoint] = field(default_factory=list)


def _resolve(lifecycles: list[BookLifecycle] | None, reader: int | None) -> list[BookLifecycle]:
    """Stats take pre-loaded lifecycles so a page can load them once (with `reader`'s reads)."""
    return load_lifecycles(reader) if lifecycles is None else lifecycles


# Same-day order of timeline events: purchase, then read, then sale - a book
# read and sold on the same day still counts as read.
_PURCHASE, _READ, _SOLD = range(3)


def get_library_timeline(
    lifecycles: list[BookLifecycle] | None = None,
    *,
    reader: int | None,
) -> LibraryTimeline:
    """Replay every purchase, read and sale in date order.

    A book leaves the unread pile once - by its first read or by being sold,
    whichever comes first (BookLifecycle.left_backlog_on). Books without a
    purchase price can't be costed and are left out.
    """
    # (day, order, kind, lifecycle); "leave" marks a book exiting the unread pile.
    events: list[tuple[date, int, str, BookLifecycle]] = []
    for lc in _resolve(lifecycles, reader):
        if lc.purchase_price is None:
            continue
        events.append((lc.purchased, _PURCHASE, "buy", lc))
        events.extend((day, _READ, "read", lc) for day in lc.reads)
        if lc.sold:
            events.append((lc.sold, _SOLD, "sell", lc))
        if lc.left_backlog_on:
            order = _SOLD if lc.left_by_sale else _READ
            events.append((lc.left_backlog_on, order, "leave", lc))
    events.sort(key=lambda event: event[:2])

    timeline = LibraryTimeline()
    owned_count = unread_count = read_count = 0
    cost = 0.0
    for day, _, kind, lc in events:
        label = day.strftime("%Y-%m-%d")
        if kind == "buy":
            owned_count += 1
            cost += (lc.purchase_price or 0) / 100.0
            timeline.purchases.append(PurchasePoint(date=label, count=owned_count, total_cost=cost))
            unread_count += 1
            timeline.unread.append(CountPoint(date=label, count=unread_count))
        elif kind == "read":
            read_count += 1
            timeline.read.append(CountPoint(date=label, count=read_count))
        elif kind == "sell":
            owned_count -= 1
            cost -= (lc.purchase_price or 0) / 100.0
            timeline.purchases.append(PurchasePoint(date=label, count=owned_count, total_cost=cost))
        else:  # leave
            unread_count -= 1
            timeline.unread.append(CountPoint(date=label, count=unread_count))

    return timeline


def get_monthly_spend(
    lifecycles: list[BookLifecycle] | None = None,
    *,
    reader: int | None,
) -> list[MonthlySpendRow]:
    """Money spent on purchases per month, in €, oldest first (gross: sales don't offset it)."""
    spend: dict[str, float] = {}
    for lc in _resolve(lifecycles, reader):
        if lc.purchase_price is None:
            continue
        key = lc.purchased.strftime("%Y-%m-01")
        spend[key] = spend.get(key, 0.0) + lc.purchase_price / 100.0
    return [MonthlySpendRow(month=month, spend=spend[month]) for month in sorted(spend)]


def get_yearly_reading_stats(
    lifecycles: list[BookLifecycle] | None = None,
    *,
    reader: int | None,
) -> list[YearlyReadingRow]:
    """Books and pages read per year, counted from reviews of purchased books.

    Every review contributes one "read" in the year of its date_read, so a
    book read more than once counts (and contributes its pages) each time.
    Pages of read works of not-yet-reviewed books are added to the year the
    work was read; works without a date_read are skipped here. `book_ids` are
    the books read that year (each once, even when re-read).

    `all_books`, `all_pages` and `all_book_ids` are the same numbers over every
    book, including ones never purchased (borrowed, from a library, ...).
    """
    by_year: dict[int, dict[str, t.Any]] = {}

    def entry(year: int) -> dict[str, t.Any]:
        return by_year.setdefault(
            year,
            {
                "year": year,
                "books": 0,
                "pages": 0,
                "book_ids": set(),
                "all_books": 0,
                "all_pages": 0,
                "all_book_ids": set(),
            },
        )

    for lc in _resolve(lifecycles, reader):
        for read in lc.reads:
            row = entry(read.year)
            row["books"] += 1
            row["pages"] += lc.pages or 0
            row["book_ids"].add(lc.book_id)

    for work_row in (
        _unreviewed_read_works(reader)
        .filter(date_read__isnull=False)
        .annotate(year=ExtractYear("date_read"))
        .values("year")
        .annotate(pages=Sum("work__number_of_pages"))
    ):
        entry(work_row["year"])["pages"] += work_row["pages"] or 0

    for book_id, date_read, pages in Review.objects.of(reader).values_list(
        "book_id", "date_read", "book__number_of_pages"
    ):
        row = entry(date_read.year)
        row["all_books"] += 1
        row["all_pages"] += pages or 0
        row["all_book_ids"].add(book_id)
    for work_row in (
        _unreviewed_read_works(reader, any_book=True)
        .filter(date_read__isnull=False)
        .annotate(year=ExtractYear("date_read"))
        .values("year")
        .annotate(pages=Sum("work__number_of_pages"))
    ):
        entry(work_row["year"])["all_pages"] += work_row["pages"] or 0

    return [
        YearlyReadingRow(
            year=row["year"],
            books=row["books"],
            pages=row["pages"],
            book_ids=sorted(row["book_ids"]),
            all_books=row["all_books"],
            all_pages=row["all_pages"],
            all_book_ids=sorted(row["all_book_ids"]),
        )
        for _, row in sorted(by_year.items())
    ]


@dataclass(frozen=True)
class FinishedRead:
    """One finished read: a review of a book, or a read work that has no review yet."""

    day: date
    key: str  # stable id of the source row: "r:<review pk>" or "w:<work pk>"
    book_id: int
    title: str
    pages: int

    @property
    def is_review(self) -> bool:
        return self.key.startswith("r:")


def load_finished_reads(reader: int | None) -> list[FinishedRead]:
    """Everything `reader` finished with a known page count, purchased or not, in two queries."""
    reads: list[FinishedRead] = []
    review_rows = (
        Review.objects.of(reader)
        .filter(book__number_of_pages__gt=0)
        .values_list("pk", "date_read", "book_id", "book__title", "book__number_of_pages")
    )
    for pk, read, book_id, book_title, book_pages in review_rows:
        reads.append(FinishedRead(read, f"r:{pk}", book_id, book_title or "", book_pages or 0))
    work_rows = (
        _unreviewed_read_works(reader, any_book=True)
        .filter(date_read__isnull=False, work__number_of_pages__gt=0)
        .values_list("work_id", "date_read", "work__book_id", "work__book__title", "work__number_of_pages")
    )
    for pk, work_read, book_id, book_title, work_pages in work_rows:
        if work_read and work_pages:
            reads.append(FinishedRead(work_read, f"w:{pk}", book_id, book_title or "", work_pages))
    return reads


def _spread_pages(reads: list[FinishedRead]) -> Mapping[date, Mapping[tuple[int, str], float]]:
    """Each finished book's pages spread over the days before it was finished.

    At least MIN_PAGES_PER_DAY a day, and never further back than the previous
    finished day (reads on the same day share that limit). Returns
    day -> (book id, title) -> pages.
    """
    finished: dict[date, list[tuple[int, str, int]]] = defaultdict(list)
    for read in reads:
        finished[read.day].append((read.book_id, read.title, read.pages))

    spread_pages: defaultdict[date, defaultdict[tuple[int, str], float]] = defaultdict(lambda: defaultdict(float))
    previous: date | None = None
    for day in sorted(finished):
        items = finished[day]
        span = max(1, sum(pages for _, _, pages in items) // MIN_PAGES_PER_DAY)
        if previous is not None:
            span = max(1, min(span, (day - previous).days))
        for offset in range(span):
            day_pages = spread_pages[day - timedelta(days=offset)]
            for book_id, title, pages in items:
                day_pages[(book_id, title)] += pages / span
        previous = day
    return spread_pages


def get_daily_pages_read(
    today: date | None = None,
    reads: list[FinishedRead] | None = None,
    days: int = 365,
    *,
    reader: int | None,
) -> list[DailyPagesRow]:
    """Approximate pages read per day for the last `days` days up to and including today.

    Uses the same spreading as get_monthly_pages_read(). Every day is returned,
    zeros included, with `items`: the books behind its pages, biggest first.
    `week` is the Monday of the day's week and `weekday` 0 (Monday) to 6.
    """
    today = today or date.today()
    if reads is None:
        reads = load_finished_reads(reader)
    spread = _spread_pages(reads)

    rows: list[DailyPagesRow] = []
    for offset in range(days - 1, -1, -1):
        day = today - timedelta(days=offset)
        day_books: Mapping[tuple[int, str], float] = spread.get(day, {})
        rows.append(
            DailyPagesRow(
                date=day.isoformat(),
                week=(day - timedelta(days=day.weekday())).isoformat(),
                weekday=day.weekday(),
                pages=round(sum(day_books.values())),
                items=[
                    PagesItem(id=book_id, title=title, pages=round(pages))
                    for (book_id, title), pages in sorted(day_books.items(), key=lambda kv: -kv[1])
                    if round(pages) > 0
                ],
            )
        )
    return rows


def get_monthly_pages_read(
    start_year: int,
    today: date | None = None,
    reads: list[FinishedRead] | None = None,
    *,
    reader: int | None,
) -> list[MonthlyPagesRow]:
    """Pages read per calendar month from start_year through the current month.

    Only the day a book was finished is known, so its pages are spread over
    the days leading up to it: at least MIN_PAGES_PER_DAY a day, and never
    further back than the previous finished book (reads on the same day share
    that limit). Counts everything read, including books never purchased (the
    `all_*` numbers of get_yearly_reading_stats()); reads without a page count
    are skipped. Every month is returned, zeros included,
    with `items`: the books (or works of them) behind its pages, biggest first.
    Pass `reads` (from load_finished_reads()) to share the queries with other stats.
    """
    today = today or date.today()
    if reads is None:
        reads = load_finished_reads(reader)

    books_per_month: Counter[tuple[int, int]] = Counter()
    for read in reads:
        if read.is_review:
            books_per_month[(read.day.year, read.day.month)] += 1

    # month -> (book id, title) -> pages
    pages_per_month: defaultdict[tuple[int, int], defaultdict[tuple[int, str], float]] = defaultdict(
        lambda: defaultdict(float)
    )
    for spread, day_books in _spread_pages(reads).items():
        month_pages = pages_per_month[(spread.year, spread.month)]
        for key, pages in day_books.items():
            month_pages[key] += pages

    rows: list[MonthlyPagesRow] = []
    for year in range(start_year, today.year + 1):
        for month in range(1, (today.month if year == today.year else 12) + 1):
            by_book: Mapping[tuple[int, str], float] = pages_per_month.get((year, month), {})
            rows.append(
                MonthlyPagesRow(
                    month=f"{year}-{month:02d}-01",
                    year=year,
                    month_num=month,
                    pages=round(sum(by_book.values())),
                    books=books_per_month[(year, month)],
                    items=[
                        PagesItem(id=book_id, title=title, pages=round(pages))
                        for (book_id, title), pages in sorted(by_book.items(), key=lambda kv: -kv[1])
                        if round(pages) > 0
                    ],
                )
            )
    return rows


def get_yearly_purchase_stats(
    lifecycles: list[BookLifecycle] | None = None,
    *,
    reader: int | None,
) -> list[YearlyPurchaseRow]:
    """Books bought and books sold per year.

    Bought is counted from the purchase_date of every purchased book, sold
    from the sale_date of the ones that left the library. `book_ids` and
    `sold_book_ids` are the books behind each count.
    """
    bought: dict[int, list[int]] = defaultdict(list)
    sold: dict[int, list[int]] = defaultdict(list)
    for lc in _resolve(lifecycles, reader):
        bought[lc.purchased.year].append(lc.book_id)
        if lc.sold:
            sold[lc.sold.year].append(lc.book_id)
    return [
        YearlyPurchaseRow(
            year=year,
            books=len(bought[year]),
            book_ids=sorted(bought[year]),
            sold=len(sold[year]),
            sold_book_ids=sorted(sold[year]),
        )
        for year in sorted(bought.keys() | sold.keys())
    ]


def get_library_summary(
    lifecycles: list[BookLifecycle] | None = None,
    *,
    reader: int | None,
) -> LibrarySummary:
    """Current-state numbers for the owned part of the library.

    Sold books are no longer owned, so they leave size / pages / unread value,
    but they keep counting as read and their cost stays in total_cost (net of
    what they were sold for).
    """
    lifecycles = _resolve(lifecycles, reader)
    owned = [lc for lc in lifecycles if lc.is_owned]
    sold = [lc for lc in lifecycles if not lc.is_owned]
    owned_read = [lc for lc in owned if lc.is_read]

    size = len(owned)
    total_pages = sum(lc.pages or 0 for lc in owned)
    read_pages = sum(lc.pages or 0 for lc in owned_read) + (
        _unreviewed_read_works(reader, owned_only=True).aggregate(p=Sum("work__number_of_pages"))["p"] or 0
    )

    spent_cents = sum(lc.purchase_price or 0 for lc in lifecycles)
    sale_cents = sum(lc.sale_price or 0 for lc in sold)
    unread_cents = sum(lc.purchase_price or 0 for lc in owned if not lc.is_read)

    return LibrarySummary(
        unread_value=unread_cents / 100.0,
        total_cost=(spent_cents - sale_cents) / 100.0,
        size=size,
        read_count=sum(lc.is_read for lc in lifecycles),
        read_percent_books=(len(owned_read) / size * 100) if size else 0.0,
        total_pages=total_pages,
        read_pages=read_pages,
        read_percent_pages=(read_pages / total_pages * 100) if total_pages else 0.0,
        sold_count=len(sold),
        sale_proceeds=sale_cents / 100.0,
    )


def _fit_slope_per_day(dates: list[date]) -> float | None:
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
    sum_xy = sum(x * y for x, y in zip(xs, ys, strict=True))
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
    today: date | None = None,
    lifecycles: list[BookLifecycle] | None = None,
    *,
    reader: int | None,
) -> list[FinishHistoryPoint]:
    """How the projected finish date has moved over the library's history.

    For every month-end (and today) since the first read, applies the same
    method as get_completion_projection() using only what was known then:
    books purchased by that date, books first-read by that date, and the
    trend fitted over the preceding PROJECTION_WINDOW_DAYS. Months with no
    usable trend (too few recent reads, or a stalled pace) have a null
    `projected` but still carry the `slow`/`fast` corridor bounds.
    """
    today = today or date.today()
    lifecycles = _resolve(lifecycles, reader)

    first_reads: list[date] = sorted(lc.first_read for lc in lifecycles if lc.first_read)
    if not first_reads:
        return []

    checkpoints = [d for d in _month_ends(first_reads[0], today) if d < today]
    checkpoints.append(today)

    def finish_at(base: date, remaining: int, books_per_year: float) -> str:
        days = round(remaining / books_per_year * 365.25)
        return (base + timedelta(days=days)).isoformat()

    history: list[FinishHistoryPoint] = []
    for cp in checkpoints:
        read_dates = first_reads[: bisect_right(first_reads, cp)]
        remaining = sum(lc.unread_on(cp) for lc in lifecycles)

        if remaining <= 0:
            done = cp.isoformat()
            history.append({"date": done, "projected": done, "slow": done, "fast": done})
            continue

        point: FinishHistoryPoint = {
            "date": cp.isoformat(),
            "projected": None,
            "rate": None,
            "slow": finish_at(read_dates[-1], remaining, CORRIDOR_SLOW_BOOKS_PER_YEAR),
            "fast": finish_at(read_dates[-1], remaining, CORRIDOR_FAST_BOOKS_PER_YEAR),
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


def get_completion_projection(
    today: date | None = None,
    lifecycles: list[BookLifecycle] | None = None,
    *,
    reader: int | None,
) -> CompletionProjection:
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
    lifecycles = _resolve(lifecycles, reader)
    owned = [lc for lc in lifecycles if lc.is_owned]
    size = len(owned)
    # Unread books still on the shelf; sold books can't be read any more.
    remaining = sum(1 for lc in owned if not lc.is_read)

    first_read_dates: list[date] = sorted(lc.first_read for lc in lifecycles if lc.first_read)
    read_count = len(first_read_dates)

    history = [CountPoint(date=d.strftime("%Y-%m-%d"), count=i) for i, d in enumerate(first_read_dates, start=1)]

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
        CountPoint(date=last_date.strftime("%Y-%m-%d"), count=read_count),
        CountPoint(date=projected_date.strftime("%Y-%m-%d"), count=read_count + remaining),
    ]
    return result


def get_median_shelf_days(
    lifecycles: list[BookLifecycle] | None = None,
    *,
    reader: int | None,
) -> int | None:
    """Median days between buying a book and first reading it.

    Books first read before their purchase date are left out.
    """
    days = [
        (lc.first_read - lc.purchased).days
        for lc in _resolve(lifecycles, reader)
        if lc.first_read and lc.first_read >= lc.purchased
    ]
    return round(median(days)) if days else None


def get_monthly_backlog_flow(
    start_year: int,
    lifecycles: list[BookLifecycle] | None = None,
    *,
    reader: int | None,
) -> list[BacklogFlowRow]:
    """Per month from start_year: books bought, first read, sold unread, and the net.

    A positive net means the unread pile grew that month. `book_ids` are the
    books behind the month: bought, first read or sold unread in it.
    """
    flow: dict[str, dict[str, t.Any]] = {}

    def bucket(d: date) -> dict[str, t.Any] | None:
        if d.year < start_year:
            return None
        key = d.strftime("%Y-%m")
        return flow.setdefault(key, {"month": key, "bought": 0, "read": 0, "sold": 0, "book_ids": set()})

    for lc in _resolve(lifecycles, reader):
        if (b := bucket(lc.purchased)) is not None:
            b["bought"] += 1
            b["book_ids"].add(lc.book_id)
        # A book leaves the backlog once: by being read, or by being sold unread.
        if lc.left_backlog_on and (b := bucket(lc.left_backlog_on)) is not None:
            b["sold" if lc.left_by_sale else "read"] += 1
            b["book_ids"].add(lc.book_id)

    return [
        BacklogFlowRow(
            month=f"{key}-01",
            bought=flow[key]["bought"],
            read=flow[key]["read"],
            sold=flow[key]["sold"],
            book_ids=sorted(flow[key]["book_ids"]),
            net=flow[key]["bought"] - flow[key]["read"] - flow[key]["sold"],
        )
        for key in sorted(flow)
    ]
