from django.core.paginator import Paginator
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import render
from django.views.decorators.http import require_GET

from ..services.book_listing import listing_queryset
from ..services.library_facets import library_facets

BOOKS_PER_PAGE = 51


@require_GET
def facet_detail(request: HttpRequest, rank: int) -> HttpResponse:
    """Every book of one facet in the library's card layout, closest to the facet's centre first."""
    facet_map = library_facets()
    facet = facet_map.facet(rank) if facet_map else None
    if facet_map is None or facet is None:
        raise Http404("No such facet")
    books = {book.pk: book for book in listing_queryset(None).filter(pk__in=facet.book_ids)}
    ordered = [books[book_id] for book_id in facet.book_ids if book_id in books]
    page = Paginator(ordered, BOOKS_PER_PAGE).get_page(request.GET.get("page", 1))
    context = {
        "facet": facet,
        "facets": facet_map.facets,
        "share_percent": facet.share * 100,
        "page": page,
        "page_url": request.path,
        "search_query": None,  # keeps the next-page link free of an empty search
        "hide_select": True,
    }
    template = "library/partials/book_list.html" if request.headers.get("HX-Request") else "library/facet_detail.html"
    return render(request, template, context)
