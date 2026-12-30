from typing import Any

from django.contrib.auth.decorators import permission_required
from django.core.exceptions import PermissionDenied
from django.core.files.uploadedfile import UploadedFile
from django.db.models import Prefetch
from django.http import HttpRequest, HttpResponse, QueryDict
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods
from django_htmx.http import HttpResponseClientRedirect

from ..access import ADD_WORK, CHANGE_WORK, DELETE_WORK, KEEP_READING, may, person, reader
from ..forms import WorkForm
from ..images.fetch import ImageRejected, prepare_scan_photo
from ..models import Book, Review, Work
from ..services import works as works_service
from ..services.ai import ai_enabled
from ..services.book_status import get_book_status
from ..services.deletion import REFUSAL, OthersDepend, delete_work
from ..services.works import works_progress
from ..services.works_researcher import WorkCandidate, find_works, scan_works
from ._helpers import error_response, parse_iso_date, positive_int

MAX_SCAN_PHOTOS = 6
MAX_SCAN_PHOTO_BYTES = 8 * 1024 * 1024


def _works(request: HttpRequest, book: Book) -> Any:
    # with the reads: deleting a work says that your own read of it goes too
    return Work.objects.with_reads(reader(request.user)).filter(book=book)


def _works_list(request: HttpRequest, book: Book, form: WorkForm | None = None) -> HttpResponse:
    return render(request, "library/partials/works_list.html", _editor(request, book, form))


def _editor(request: HttpRequest, book: Book, form: WorkForm | None = None) -> dict[str, Any]:
    return {"book": book, "works": _works(request, book), "form": form or WorkForm(), "ai_enabled": ai_enabled()}


def _progress(request: HttpRequest, work_id: int, *, date_changed: bool = False) -> HttpResponse:
    """What a changed read of a work changes elsewhere on the book page, all out-of-band: the control that was used
    stays as it is, with the focus."""
    me = person(request).pk
    books = Book.objects.prefetch_related(
        Prefetch("reviews", queryset=Review.objects.of(me)), Prefetch("works", queryset=Work.objects.with_reads(me))
    )
    book = books.get(works=work_id)
    progress = works_progress(book, book.works.all())
    context = {
        "book": book,
        "work": None if date_changed else next(work for work in book.works.all() if work.pk == work_id),
        "works_progress": progress,
        "status": get_book_status(book, progress.read_count),
        "changed": True,
    }
    return render(request, "library/partials/works_changed.html", context)


@require_http_methods(["GET"])
def works_manage(request: HttpRequest, book_id: int) -> HttpResponse:
    """The works editor: for someone who adds or edits works (anyone sees the works on the book page)."""
    if not (may(request.user, ADD_WORK) or may(request.user, CHANGE_WORK)):
        raise PermissionDenied
    book = get_object_or_404(Book.objects.with_cover(), pk=book_id)
    return render(request, "library/works_manage.html", _editor(request, book))


@require_http_methods(["POST"])
@permission_required(ADD_WORK, raise_exception=True)
def work_add(request: HttpRequest, book_id: int) -> HttpResponse:
    book = get_object_or_404(Book, pk=book_id)
    form = WorkForm(request.POST)
    if form.is_valid():
        works_service.add_work(book, **form.cleaned_data, reader=reader(request.user))
        return _works_list(request, book)
    return _works_list(request, book, form)


@require_http_methods(["DELETE"])
@permission_required(DELETE_WORK, raise_exception=True)
def work_delete(request: HttpRequest, book_id: int, work_id: int) -> HttpResponse:
    book = get_object_or_404(Book, pk=book_id)
    try:
        delete_work(get_object_or_404(Work, pk=work_id, book=book), person(request).pk)
    except OthersDepend:
        return HttpResponse(REFUSAL, status=409, content_type="text/plain")
    return _works_list(request, book)


@require_http_methods(["PATCH"])
@permission_required(KEEP_READING, raise_exception=True)
def work_set_read(request: HttpRequest, work_id: int) -> HttpResponse:
    """Say whether you read the work: the wanted state is sent (`read` = "true" from a ticked box, over the "false"
    always sent with it), so a repeated request changes nothing."""
    work = get_object_or_404(Work, pk=work_id)
    states = set(QueryDict(request.body).getlist("read"))
    if not states or states - {"true", "false"}:
        return error_response("Say whether it was read")
    works_service.set_read(work, person(request).pk, "true" in states)
    return _progress(request, work_id)


@require_http_methods(["PATCH"])
@permission_required(CHANGE_WORK, raise_exception=True)
def work_update_pages(request: HttpRequest, work_id: int) -> HttpResponse:
    work = get_object_or_404(Work, pk=work_id)
    works_service.set_number_of_pages(work, positive_int(QueryDict(request.body).get("number_of_pages")))
    work = Work.objects.with_reads(reader(request.user)).get(pk=work_id)
    return render(request, "library/partials/work_item.html", {"work": work})


@require_http_methods(["PATCH"])
@permission_required(KEEP_READING, raise_exception=True)
def work_update_date_read(request: HttpRequest, work_id: int) -> HttpResponse:
    work = get_object_or_404(Work, pk=work_id)
    try:
        date_read = parse_iso_date(QueryDict(request.body).get("date_read"))
    except ValueError:
        return error_response("Invalid date")
    works_service.set_date_read(work, person(request).pk, date_read)
    return _progress(request, work_id, date_changed=True)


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
@permission_required(ADD_WORK, raise_exception=True)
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
@permission_required(ADD_WORK, raise_exception=True)
def works_scan(request: HttpRequest, book_id: int) -> HttpResponse:
    book = get_object_or_404(Book, pk=book_id)
    photos, error = _scan_photos(request.FILES.getlist("photos"))
    if error:
        return _works_preview(request, book, [], error)
    candidates, error = scan_works(book, photos)
    return _works_preview(request, book, candidates, error)


@require_http_methods(["POST"])
@permission_required(ADD_WORK, raise_exception=True)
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
