import logging
from collections.abc import Iterable
from typing import Any

from django.http import HttpRequest, HttpResponse, HttpResponseRedirect
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods
from django_htmx.http import (
    HttpResponseClientRedirect,
    HttpResponseClientRefresh,
)

from ..forms import ListForm
from ..models import Book, List, ListAssignment
from ..services import lists as list_service

logger = logging.getLogger(__name__)


def _list_detail_context(list_: List, **extra: Any) -> dict[str, Any]:
    return {
        "list": list_,
        "assignments": list_service.assignments_with_other_lists(list_),
        "rename_form": extra.pop("rename_form", ListForm(initial={"name": list_.name})),
        **extra,
    }


def _render_list_books(request: HttpRequest, list_: List) -> HttpResponse:
    return render(
        request,
        "library/partials/list_books.html",
        _list_detail_context(list_),
    )


@require_http_methods(["GET"])
def list_index(request: HttpRequest) -> HttpResponse:
    return render(
        request,
        "library/lists.html",
        {
            "lists": list_service.lists_with_covers(),
            "form": ListForm(),
        },
    )


@require_http_methods(["POST"])
def list_create(request: HttpRequest) -> HttpResponse:
    form = ListForm(request.POST)
    if not form.is_valid():
        return render(
            request,
            "library/lists.html",
            {
                "lists": list_service.lists_with_covers(),
                "form": form,
            },
        )

    list_ = list_service.create_list(form.cleaned_data["name"])
    return HttpResponseRedirect(reverse("library:list_detail", args=(list_.pk,)))


@require_http_methods(["GET"])
def list_detail(request: HttpRequest, list_id: int) -> HttpResponse:
    list_ = get_object_or_404(List, pk=list_id)
    return render(request, "library/list_detail.html", _list_detail_context(list_))


@require_http_methods(["POST"])
def list_rename(request: HttpRequest, list_id: int) -> HttpResponse:
    list_ = get_object_or_404(List, pk=list_id)
    form = ListForm(request.POST)
    if not form.is_valid():
        return render(
            request,
            "library/list_detail.html",
            _list_detail_context(list_, rename_form=form),
        )

    list_.name = form.cleaned_data["name"]
    list_.save(update_fields=["name"])
    return HttpResponseRedirect(reverse("library:list_detail", args=(list_.pk,)))


@require_http_methods(["POST"])
def list_delete(request: HttpRequest, list_id: int) -> HttpResponse:
    # Books are untouched: only the list and its assignments are deleted.
    get_object_or_404(List, pk=list_id).delete()
    return HttpResponseClientRedirect(reverse("library:list_index"))


@require_http_methods(["POST"])
def list_add_books(request: HttpRequest, list_id: int | None = None) -> HttpResponse:
    """Add books to an existing list (from the URL or POST `list_id`), or to a
    new list when `new_list_name` is posted."""
    on_detail_page = list_id is not None
    if list_id is None and request.POST.get("list_id"):
        list_id = int(request.POST["list_id"])

    if list_id is not None:
        list_ = get_object_or_404(List, pk=list_id)
    else:
        form = ListForm({"name": request.POST.get("new_list_name", "")})
        if not form.is_valid():
            return HttpResponse("Enter a list name or pick a list.", status=400)
        list_ = list_service.create_list(form.cleaned_data["name"])

    requested = [int(i) for i in request.POST.getlist("book_ids") if i.isdigit()]
    existing = set(Book.objects.filter(pk__in=requested).values_list("pk", flat=True))
    book_ids = [i for i in dict.fromkeys(requested) if i in existing]
    added = list_service.add_books(list_, book_ids)

    if on_detail_page:
        return _render_list_books(request, list_)
    return render(
        request,
        "library/partials/list_add_result.html",
        {"list": list_, "added": added},
    )


@require_http_methods(["POST"])
def list_remove_book(request: HttpRequest, list_id: int, book_id: int) -> HttpResponse:
    list_ = get_object_or_404(List, pk=list_id)
    list_service.remove_book(list_, book_id)
    return _render_list_books(request, list_)


@require_http_methods(["POST"])
def book_add_to_list(request: HttpRequest, book_id: int) -> HttpResponse:
    """Add a book to an existing list (POST `list_id`) or to a new list
    (POST `new_list_name`) from the book page."""
    book = get_object_or_404(Book, pk=book_id)
    list_id = request.POST.get("list_id", "")
    if list_id:
        if not list_id.isdigit():
            return HttpResponse("Invalid list.", status=400)
        list_ = get_object_or_404(List, pk=int(list_id))
    else:
        form = ListForm({"name": request.POST.get("new_list_name", "")})
        if not form.is_valid():
            return HttpResponse("Enter a list name or pick a list.", status=400)
        list_ = list_service.create_list(form.cleaned_data["name"])

    list_service.add_books(list_, [book.pk])
    return HttpResponseClientRefresh()


@require_http_methods(["POST"])
def book_remove_from_list(request: HttpRequest, book_id: int, list_id: int) -> HttpResponse:
    """Remove a book from a list from the book page; refreshes the page so
    every place showing the book's lists updates."""
    list_ = get_object_or_404(List, pk=list_id)
    list_service.remove_book(list_, book_id)
    return HttpResponseClientRefresh()


@require_http_methods(["POST"])
def list_move_book(request: HttpRequest, list_id: int, book_id: int) -> HttpResponse:
    """Move a book next to a neighbour; expects exactly one of `before`/`after`."""
    list_ = get_object_or_404(List, pk=list_id)
    before, after = request.POST.get("before"), request.POST.get("after")
    try:
        list_service.move_book(
            list_,
            book_id,
            before_id=int(before) if before else None,
            after_id=int(after) if after else None,
        )
    except (ValueError, ListAssignment.DoesNotExist):
        return HttpResponse(status=400)
    return HttpResponse(status=204)


@require_http_methods(["GET"])
def list_book_search(request: HttpRequest, list_id: int) -> HttpResponse:
    list_ = get_object_or_404(List, pk=list_id)
    query = (request.GET.get("q") or "").strip()
    books: Iterable[Book] = []
    if query:
        in_list = list_.assignments.values_list("book_id", flat=True)
        books = Book.objects.search(query).exclude(pk__in=in_list)[:10]
    return render(
        request,
        "library/partials/list_search_results.html",
        {"list": list_, "books": books, "query": query},
    )
