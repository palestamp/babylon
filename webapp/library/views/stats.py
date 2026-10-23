import logging
from datetime import datetime, timedelta

from django.http import HttpRequest, HttpResponse
from django.shortcuts import render
from django.views.decorators.http import require_GET

from ..services.book_lifecycle import load_lifecycles
from ..services.library_stats import (
    CountPoint,
    get_completion_projection,
    get_library_summary,
    get_library_timeline,
    get_median_shelf_days,
    get_monthly_backlog_flow,
    get_monthly_pages_read,
    get_monthly_spend,
    get_projected_finish_history,
    get_yearly_purchase_stats,
    get_yearly_reading_stats,
)

logger = logging.getLogger(__name__)


@require_GET
def library_cost_graph(request: HttpRequest) -> HttpResponse:
    lifecycles = load_lifecycles()
    timeline = get_library_timeline(lifecycles)

    # The three timeline graphs show a rolling two-year window.
    cutoff = (datetime.today() - timedelta(days=2 * 365)).strftime("%Y-%m-%d")

    def recent[P: CountPoint](rows: list[P]) -> list[P]:
        return [r for r in rows if r["date"] >= cutoff]

    # The remaining graphs start at a fixed year rather than a rolling window.
    start_year = 2022
    start_date = f"{start_year}-01-01"

    return render(
        request,
        "library/library_cost_graph.html",
        {
            "books_chart_data": recent(timeline.purchases),
            "unread_chart_data": recent(timeline.unread),
            "read_chart_data": recent(timeline.read),
            "monthly_spend_chart_data": [r for r in get_monthly_spend(lifecycles) if r["month"] >= cutoff],
            "summary": get_library_summary(lifecycles),
            "yearly_chart_data": [r for r in get_yearly_reading_stats(lifecycles) if r["year"] >= start_year],
            "yearly_purchase_chart_data": [r for r in get_yearly_purchase_stats(lifecycles) if r["year"] >= start_year],
            "monthly_pages_chart_data": get_monthly_pages_read(start_year),
            "completion_projection": get_completion_projection(lifecycles=lifecycles),
            "median_shelf_days": get_median_shelf_days(lifecycles),
            "backlog_flow_chart_data": get_monthly_backlog_flow(start_year, lifecycles),
            "projected_finish_chart_data": [
                r for r in get_projected_finish_history(lifecycles=lifecycles) if r["date"] >= start_date
            ],
        },
    )
