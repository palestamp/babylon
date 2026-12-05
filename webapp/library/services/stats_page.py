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


def stats_page_context() -> dict[str, Any]:
    """Everything the library stats page charts, from one pass over the lifecycles."""
    lifecycles = load_lifecycles()
    reads = load_finished_reads()
    timeline = get_library_timeline(lifecycles)

    cutoff = (datetime.today() - timedelta(days=TIMELINE_WINDOW_DAYS)).strftime("%Y-%m-%d")

    def recent[P: CountPoint](rows: list[P]) -> list[P]:
        return [r for r in rows if r["date"] >= cutoff]

    start_year = STATS_START_YEAR
    start_date = f"{start_year}-01-01"

    return {
        "books_chart_data": recent(timeline.purchases),
        "unread_chart_data": recent(timeline.unread),
        "read_chart_data": recent(timeline.read),
        "monthly_spend_chart_data": [r for r in get_monthly_spend(lifecycles) if r["month"] >= cutoff],
        "summary": get_library_summary(lifecycles),
        "yearly_chart_data": [r for r in get_yearly_reading_stats(lifecycles) if r["year"] >= start_year],
        "yearly_purchase_chart_data": [r for r in get_yearly_purchase_stats(lifecycles) if r["year"] >= start_year],
        "monthly_pages_chart_data": get_monthly_pages_read(start_year, reads=reads),
        "daily_pages_chart_data": get_daily_pages_read(reads=reads),
        "reading_budget": compute_reading_budget(lifecycles, reads),
        "completion_projection": get_completion_projection(lifecycles=lifecycles),
        "median_shelf_days": get_median_shelf_days(lifecycles),
        "backlog_flow_chart_data": get_monthly_backlog_flow(start_year, lifecycles),
        "projected_finish_chart_data": [
            r for r in get_projected_finish_history(lifecycles=lifecycles) if r["date"] >= start_date
        ],
    }
