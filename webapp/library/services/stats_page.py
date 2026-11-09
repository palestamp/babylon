from datetime import datetime, timedelta
from typing import Any

from django.urls import reverse

from library.models import Book
from library.services.book_lifecycle import load_lifecycles
from library.services.library_facets import library_facets
from library.services.library_stats import (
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

# The timeline graphs show a rolling window of this many days.
TIMELINE_WINDOW_DAYS = 2 * 365
# The remaining graphs start at a fixed year rather than a rolling window.
STATS_START_YEAR = 2022


def facets_context() -> dict[str, Any] | None:
    """The library's facets and their map for the stats page (two queries), or None without enough embeddings."""
    facet_map = library_facets()
    if facet_map is None:
        return None
    titles = dict(Book.objects.filter(pk__in=[point.book_id for point in facet_map.points]).values_list("pk", "title"))
    names = {facet.rank: facet.name for facet in facet_map.facets}
    centres = []
    for facet in facet_map.facets:
        members = [point for point in facet_map.points if point.facet == facet.rank]
        centres.append(
            {
                "facet": facet.rank,
                "name": facet.name,
                "x": sum(point.x for point in members) / len(members),
                "y": sum(point.y for point in members) / len(members),
                "url": reverse("library:facet_detail", args=(facet.rank,)),
            }
        )
    return {
        "book_count": facet_map.book_count,
        "effective": facet_map.effective_facets,
        "evenness_percent": facet_map.evenness * 100,
        "facets": [
            {
                "rank": facet.rank,
                "name": facet.name,
                "size": facet.size,
                "percent": facet.share * 100,
                "books": [(book_id, titles.get(book_id, "")) for book_id in facet.sample_book_ids],
            }
            for facet in facet_map.facets
        ],
        "map": {
            "points": [
                {
                    "title": titles.get(point.book_id, ""),
                    "x": round(point.x, 4),
                    "y": round(point.y, 4),
                    "facet": point.facet,
                    "facet_name": names[point.facet],
                    "url": reverse("library:book_detail", args=(point.book_id,)),
                }
                for point in facet_map.points
            ],
            "centres": centres,
        },
    }


def stats_page_context() -> dict[str, Any]:
    """Everything the library stats page charts, from one pass over the lifecycles."""
    lifecycles = load_lifecycles()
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
        "facets": facets_context(),
        "yearly_chart_data": [r for r in get_yearly_reading_stats(lifecycles) if r["year"] >= start_year],
        "yearly_purchase_chart_data": [r for r in get_yearly_purchase_stats(lifecycles) if r["year"] >= start_year],
        "monthly_pages_chart_data": get_monthly_pages_read(start_year),
        "completion_projection": get_completion_projection(lifecycles=lifecycles),
        "median_shelf_days": get_median_shelf_days(lifecycles),
        "backlog_flow_chart_data": get_monthly_backlog_flow(start_year, lifecycles),
        "projected_finish_chart_data": [
            r for r in get_projected_finish_history(lifecycles=lifecycles) if r["date"] >= start_date
        ],
    }
