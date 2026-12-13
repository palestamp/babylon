from datetime import datetime, timedelta
from typing import Any

from library.services.book_lifecycle import load_lifecycles
from library.services.library_stats import (
    CountPoint,
    get_completion_projection,
    get_daily_pages_read,
    get_library_summary,
    get_library_timeline,
    get_median_shelf_days,
    get_monthly_backlog_flow,
    get_monthly_pages_read,
    get_monthly_spend,
    get_projected_finish_history,
    get_yearly_purchase_stats,
    get_yearly_reading_stats,
    load_finished_reads,
)
from library.services.reading_budget import compute_reading_budget

# The timeline graphs show a rolling window of this many days.
TIMELINE_WINDOW_DAYS = 2 * 365
# The remaining graphs start at a fixed year rather than a rolling window.
STATS_START_YEAR = 2022


def stats_page_context(reader: int | None, *, reading: bool, library: bool) -> dict[str, Any]:
    """What the stats page charts, from one pass over the lifecycles: the `reading` section (`reader`'s books and
    pages read) and the `library` section (cost, size, backlog, projections, the reading budget), each only if
    asked for."""
    lifecycles = load_lifecycles(reader)
    reads = load_finished_reads(reader)
    start_year = STATS_START_YEAR
    start_date = f"{start_year}-01-01"
    context: dict[str, Any] = {"reading_section": reading, "library_section": library}
    if reading:
        context |= {
            "yearly_chart_data": [
                r for r in get_yearly_reading_stats(lifecycles, reader=reader) if r["year"] >= start_year
            ],
            "monthly_pages_chart_data": get_monthly_pages_read(start_year, reads=reads, reader=reader),
            "daily_pages_chart_data": get_daily_pages_read(reads=reads, reader=reader),
        }
    if not library:
        return context

    timeline = get_library_timeline(lifecycles, reader=reader)
    cutoff = (datetime.today() - timedelta(days=TIMELINE_WINDOW_DAYS)).strftime("%Y-%m-%d")

    def recent[P: CountPoint](rows: list[P]) -> list[P]:
        return [r for r in rows if r["date"] >= cutoff]

    return context | {
        "books_chart_data": recent(timeline.purchases),
        "unread_chart_data": recent(timeline.unread),
        "read_chart_data": recent(timeline.read),
        "monthly_spend_chart_data": [r for r in get_monthly_spend(lifecycles, reader=reader) if r["month"] >= cutoff],
        "summary": get_library_summary(lifecycles, reader=reader),
        "yearly_purchase_chart_data": [
            r for r in get_yearly_purchase_stats(lifecycles, reader=reader) if r["year"] >= start_year
        ],
        "reading_budget": compute_reading_budget(lifecycles, reads),
        "completion_projection": get_completion_projection(lifecycles=lifecycles, reader=reader),
        "median_shelf_days": get_median_shelf_days(lifecycles, reader=reader),
        "backlog_flow_chart_data": get_monthly_backlog_flow(start_year, lifecycles, reader=reader),
        "projected_finish_chart_data": [
            r for r in get_projected_finish_history(lifecycles=lifecycles, reader=reader) if r["date"] >= start_date
        ],
    }
