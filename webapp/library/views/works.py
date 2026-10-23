from typing import Any

from django.core.files.uploadedfile import UploadedFile
from django.http import HttpRequest, HttpResponse, QueryDict
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods
from django_htmx.http import HttpResponseClientRedirect

from ..forms import WorkForm
from ..images.fetch import ImageRejected, prepare_scan_photo
from ..models import Book, Work
from ..services import works as works_service
from ..services.works_researcher import WorkCandidate, find_works, scan_works
from ._helpers import error_response, parse_iso_date, positive_int

MAX_SCAN_PHOTOS = 6
MAX_SCAN_PHOTO_BYTES = 8 * 1024 * 1024


def _works_list(request: HttpRequest, book: Book, form: WorkForm | None = None) -> HttpResponse:
    context = {"book": book, "works": book.works.all(), "form": form or WorkForm()}
    return render(request, "library/partials/works_list.html", context)


def _work_item(request: HttpRequest, work: Work) -> HttpResponse:
    return render(request, "library/partials/work_item.html", {"work": work, "allow_modify": True})


@require_http_methods(["GET"])
def works_manage(request: HttpRequest, book_id: int) -> HttpResponse:
    book = get_object_or_404(Book.objects.with_cover(), pk=book_id)
    context = {"book": book, "works": book.works.all(), "form": WorkForm()}
    return render(request, "library/works_manage.html", context)


@require_http_methods(["POST"])
def work_add(request: HttpRequest, book_id: int) -> HttpResponse:
    book = get_object_or_404(Book, pk=book_id)
    form = WorkForm(request.POST)
    if form.is_valid():
        works_service.add_work(book, **form.cleaned_data)
        return _works_list(request, book)
    return _works_list(request, book, form)


@require_http_methods(["DELETE"])
def work_delete(request: HttpRequest, book_id: int, work_id: int) -> HttpResponse:
    book = get_object_or_404(Book, pk=book_id)
    get_object_or_404(Work, pk=work_id, book=book).delete()
    return _works_list(request, book)


@require_http_methods(["PATCH"])
def work_toggle_read(request: HttpRequest, work_id: int) -> HttpResponse:
    work = get_object_or_404(Work, pk=work_id)
    works_service.toggle_read(work)
    return _work_item(request, work)


@require_http_methods(["PATCH"])
def work_update_pages(request: HttpRequest, work_id: int) -> HttpResponse:
    work = get_object_or_404(Work, pk=work_id)
    works_service.set_number_of_pages(work, positive_int(QueryDict(request.body).get("number_of_pages")))
    return _work_item(request, work)


@require_http_methods(["PATCH"])
def work_update_date_read(request: HttpRequest, work_id: int) -> HttpResponse:
    work = get_object_or_404(Work, pk=work_id)
    try:
        date_read = parse_iso_date(QueryDict(request.body).get("date_read"))
    except ValueError:
        return error_response("Invalid date")
    works_service.set_date_read(work, date_read)
    return _work_item(request, work)


def _works_preview(
    request: HttpRequest, book: Book, candidates: list[WorkCandidate], error: str | None
) -> HttpResponse:
    existing = {title.lower(): pages for title, pages in book.works.values_list("title", "number_of_pages")}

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


def _scan_photos(files: list[UploadedFile[Any]]) -> tuple[list[tuple[bytes, str]], str | None]:
    """Prepared photos for a scan, or an error message when the upload is unusable."""
    too_big = "Only images up to 8 MB are supported."
    if not 1 <= len(files) <= MAX_SCAN_PHOTOS:
        return [], f"Choose between 1 and {MAX_SCAN_PHOTOS} photos."
    if any((f.size or 0) > MAX_SCAN_PHOTO_BYTES for f in files):
        return [], too_big
    try:
        return [prepare_scan_photo(f.read()) for f in files], None
    except ImageRejected:
        return [], too_big


@require_http_methods(["POST"])
def works_scan(request: HttpRequest, book_id: int) -> HttpResponse:
    book = get_object_or_404(Book, pk=book_id)
    photos, error = _scan_photos(request.FILES.getlist("photos"))
    if error:
        return _works_preview(request, book, [], error)
    candidates, error = scan_works(book, photos)
    return _works_preview(request, book, candidates, error)


@require_http_methods(["POST"])
def works_import(request: HttpRequest, book_id: int) -> HttpResponse:
    book = get_object_or_404(Book, pk=book_id)
    titles = request.POST.getlist("title")
    pages = request.POST.getlist("pages")
    selected = set(request.POST.getlist("selected"))
    rows = [
        (title, positive_int(pages[index]) if index < len(pages) else None)
        for index, title in enumerate(titles)
        if str(index) in selected
    ]
    works_service.import_titles(book, rows)
    return HttpResponseClientRedirect(reverse("library:works_manage", args=(book.pk,)))
