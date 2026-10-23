import logging
from datetime import date

from django.db import transaction
from django.http import HttpRequest, HttpResponse, QueryDict
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods
from django_htmx.http import (
    HttpResponseClientRedirect,
)

from ..forms import WorkForm
from ..images.fetch import ImageRejected, prepare_scan_photo
from ..models import Book, Work
from ..services.works import add_work
from ..services.works_researcher import WorkCandidate, find_works, scan_works

logger = logging.getLogger(__name__)


MAX_SCAN_PHOTOS = 6
MAX_SCAN_PHOTO_BYTES = 8 * 1024 * 1024


@require_http_methods(["GET"])
def works_manage(request: HttpRequest, book_id: int) -> HttpResponse:
    book = get_object_or_404(Book.objects.with_cover(), pk=book_id)
    works = book.works.all()

    return render(
        request,
        "library/works_manage.html",
        {
            "book": book,
            "works": works,
            "form": WorkForm(),
        },
    )


@require_http_methods(["POST"])
def work_add(request: HttpRequest, book_id: int) -> HttpResponse:
    book = get_object_or_404(Book, pk=book_id)
    work_form = WorkForm(request.POST)

    if work_form.is_valid():
        add_work(book, **work_form.cleaned_data)

        # Return updated works list
        works = book.works.all()
        return render(
            request,
            "library/partials/works_list.html",
            {
                "book": book,
                "works": works,
                "form": WorkForm(),  # Fresh form
            },
        )

    # Return form with errors
    works = book.works.all()
    return render(
        request,
        "library/partials/works_list.html",
        {
            "book": book,
            "works": works,
            "form": work_form,
        },
    )


@require_http_methods(["DELETE"])
def work_delete(request: HttpRequest, book_id: int, work_id: int) -> HttpResponse:
    book = get_object_or_404(Book, pk=book_id)
    work = get_object_or_404(Work, pk=work_id, book=book)
    work.delete()

    # Return updated works list
    works = book.works.all()
    return render(
        request,
        "library/partials/works_list.html",
        {
            "book": book,
            "works": works,
            "form": WorkForm(),  # Fresh form
        },
    )


@require_http_methods(["PATCH"])
def work_toggle_read(request: HttpRequest, work_id: int) -> HttpResponse:
    work = get_object_or_404(Work, pk=work_id)
    work.read = not work.read
    work.date_read = date.today() if work.read else None
    work.save()

    # Return updated work item
    return render(
        request,
        "library/partials/work_item.html",
        {"work": work, "allow_modify": True},
    )


@require_http_methods(["PATCH"])
def work_update_pages(request: HttpRequest, work_id: int) -> HttpResponse:
    work = get_object_or_404(Work, pk=work_id)
    raw = QueryDict(request.body).get("number_of_pages", "").strip()
    work.number_of_pages = int(raw) if raw.isdigit() and int(raw) > 0 else None
    work.save()

    return render(
        request,
        "library/partials/work_item.html",
        {"work": work, "allow_modify": True},
    )


@require_http_methods(["PATCH"])
def work_update_date_read(request: HttpRequest, work_id: int) -> HttpResponse:
    work = get_object_or_404(Work, pk=work_id)
    raw = QueryDict(request.body).get("date_read", "").strip()
    try:
        parsed = date.fromisoformat(raw) if raw else None
    except ValueError:
        return HttpResponse("Invalid date", status=400)
    work.date_read = parsed
    work.read = parsed is not None
    work.save()

    return render(
        request,
        "library/partials/work_item.html",
        {"work": work, "allow_modify": True},
    )


def _works_preview(
    request: HttpRequest, book: Book, candidates: list[WorkCandidate], error: str | None
) -> HttpResponse:
    existing = dict(book.works.values_list("title", "number_of_pages"))
    existing = {title.lower(): pages for title, pages in existing.items()}

    return render(
        request,
        "library/partials/works_lookup_preview.html",
        {
            "book": book,
            "error": error,
            "candidates": [
                {
                    "title": c.title,
                    "number_of_pages": c.number_of_pages,
                    "exists": c.title.lower() in existing,
                    "changes": c.title.lower() not in existing
                    or (c.number_of_pages is not None and c.number_of_pages != existing[c.title.lower()]),
                }
                for c in candidates
            ],
        },
    )


@require_http_methods(["POST"])
def works_lookup(request: HttpRequest, book_id: int) -> HttpResponse:
    book = get_object_or_404(Book, pk=book_id)
    candidates, error = find_works(book)
    return _works_preview(request, book, candidates, error)


@require_http_methods(["POST"])
def works_scan(request: HttpRequest, book_id: int) -> HttpResponse:
    book = get_object_or_404(Book, pk=book_id)
    files = request.FILES.getlist("photos")
    error: str | None
    if not 1 <= len(files) <= MAX_SCAN_PHOTOS:
        error = f"Choose between 1 and {MAX_SCAN_PHOTOS} photos."
    elif any((f.size or 0) > MAX_SCAN_PHOTO_BYTES for f in files):
        error = "Only images up to 8 MB are supported."
    else:
        try:
            photos = [prepare_scan_photo(f.read()) for f in files]
        except ImageRejected:
            error = "Only images up to 8 MB are supported."
        else:
            candidates, error = scan_works(book, photos)
            return _works_preview(request, book, candidates, error)
    return _works_preview(request, book, [], error)


@require_http_methods(["POST"])
def works_import(request: HttpRequest, book_id: int) -> HttpResponse:
    book = get_object_or_404(Book, pk=book_id)
    titles = request.POST.getlist("title")
    pages = request.POST.getlist("pages")
    selected = set(request.POST.getlist("selected"))

    with transaction.atomic():
        saved = list(book.works.all())
        existing = {work.title.lower(): work for work in saved}
        in_order: dict[int, Work] = {}  # keyed by id(), insertion-ordered
        created: list[Work] = []
        updated: dict[int, Work] = {}
        for index, raw_title in enumerate(titles):
            title = raw_title.strip()
            if str(index) not in selected or not title:
                continue
            raw = pages[index].strip() if index < len(pages) else ""
            number_of_pages = int(raw) if raw.isdigit() and int(raw) > 0 else None
            work = existing.get(title.lower())
            if work:
                if number_of_pages is not None and work.number_of_pages != number_of_pages:
                    work.number_of_pages = number_of_pages
                    updated[id(work)] = work
            else:
                work = Work(book=book, title=title, number_of_pages=number_of_pages)
                existing[title.lower()] = work
                created.append(work)
            in_order.setdefault(id(work), work)

        # Saved works follow the order of the contents; the rest keep their order after them.
        rest = [w for w in saved if id(w) not in in_order]
        for position, work in enumerate([*in_order.values(), *rest]):
            if work.position != position:
                work.position = position
                if work.pk:
                    updated[id(work)] = work
        Work.objects.bulk_create(created)
        Work.objects.bulk_update(updated.values(), ["number_of_pages", "position"])

    return HttpResponseClientRedirect(reverse("library:works_manage", args=(book.pk,)))
