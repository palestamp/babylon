from django.http import HttpRequest, HttpResponse
from django.shortcuts import render
from django.views.decorators.http import require_GET

from ..services.stats_page import stats_page_context


@require_GET
def library_cost_graph(request: HttpRequest) -> HttpResponse:
    return render(request, "library/library_cost_graph.html", stats_page_context())
