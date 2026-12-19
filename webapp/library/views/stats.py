from django.core.exceptions import PermissionDenied
from django.http import HttpRequest, HttpResponse
from django.shortcuts import render
from django.views.decorators.http import require_GET

from ..access import KEEP_READING, VIEW_LIBRARY_STATS, may, reader
from ..services.stats_page import stats_page_context


@require_GET
def library_cost_graph(request: HttpRequest) -> HttpResponse:
    """The stats page: one's own reading (`keep_reading`) and the library's cost and counts (`view_library_stats`)."""
    reading, library = may(request.user, KEEP_READING), may(request.user, VIEW_LIBRARY_STATS)
    if not (reading or library):
        raise PermissionDenied
    context = stats_page_context(reader(request.user), reading=reading, library=library)
    return render(request, "library/library_cost_graph.html", context)
