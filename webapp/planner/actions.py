"""What every writing view needs: undo, the report of what moved, and saying why something is refused."""

from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from datetime import datetime
from functools import wraps

from django.contrib import messages
from django.db import transaction
from django.db.models import Model, QuerySet
from django.http import Http404, HttpRequest, HttpResponse, HttpResponseRedirect
from django.shortcuts import get_object_or_404
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_http_methods

from .services import history, scheduler
from .services.editing import PlannerError

View = Callable[..., HttpResponse]


def reports_moves(view: View) -> View:
    """After an action, tell which steps the re-plan moved."""

    @wraps(view)
    def wrapper(request: HttpRequest, *args: object, **kwargs: object) -> HttpResponse:
        with scheduler.record_moves() as moves:
            response = view(request, *args, **kwargs)
        summary = scheduler.describe_moves(moves)
        if summary:
            messages.info(request, summary)
        return response

    return wrapper


def undoable(label: str) -> Callable[[View], View]:
    """Make a change you can undo: what you had before is kept, and the page gets an Undo button."""

    def decorate(view: View) -> View:
        @wraps(view)
        def wrapper(request: HttpRequest, *args: object, **kwargs: object) -> HttpResponse:
            if request.method != "POST":
                return view(request, *args, **kwargs)
            with history.recorded(label) as change:
                response = view(request, *args, **kwargs)
            revision = change.revision
            if revision is not None:
                where = response.get("Location", "")
                context = {
                    "label": label,
                    "revision": revision,
                    "next": where if where.startswith("/planner/") else "",
                }
                messages.info(request, render_to_string("planner/partials/undo_message.html", context, request))
            return response

        return wrapper

    return decorate


def action(label: str, *, form: bool = False) -> Callable[[View], View]:
    """A view that changes the planner: undoable as `label`, and it says what moved. POST only, unless it also shows a
    `form`."""

    def decorate(view: View) -> View:
        return require_http_methods(["GET", "POST"] if form else ["POST"])(reports_moves(undoable(label)(view)))

    return decorate


@contextmanager
def refusals(request: HttpRequest) -> Iterator[None]:
    """A change that isn't allowed is a warning on the page, not an error, and leaves nothing behind."""
    try:
        with transaction.atomic():
            yield
    except PlannerError as error:
        messages.warning(request, str(error))


def warn_overlaps(request: HttpRequest, titles: Sequence[str]) -> None:
    if titles:
        messages.warning(request, f"It overlaps {', '.join(titles)} there.")


# --- where to go next


def detail_url(series_id: int) -> str:
    return reverse("planner:series_detail", args=(series_id,))


def next_url(request: HttpRequest) -> str | None:
    """Where a form says to go back to (`next`): only a path inside the planner, never another site."""
    wanted = request.POST.get("next", "")
    if wanted.startswith("/planner/") and url_has_allowed_host_and_scheme(wanted, allowed_hosts={request.get_host()}):
        return wanted
    return None


def back(request: HttpRequest, series_id: int | None = None) -> HttpResponse:
    """Back to the page the action was made on (`next`), else to the page of its series (or the week)."""
    fallback = reverse("planner:week") if series_id is None else detail_url(series_id)
    return HttpResponseRedirect(next_url(request) or fallback)


# --- what a form posted


def posted_object[M: Model](request: HttpRequest, found: type[M] | QuerySet[M], name: str = "id") -> M:
    value = request.POST.get(name, "")
    if not value.isdecimal():
        raise Http404("No such thing")
    return get_object_or_404(found, pk=int(value))


def posted_occurrence(request: HttpRequest) -> datetime:
    """The occurrence an action is about: the start its rule gives it."""
    try:
        original = datetime.fromisoformat(request.POST.get("start", ""))
    except ValueError:
        original = None
    if original is None or original.tzinfo is None:
        raise PlannerError("No such occurrence.")
    return original


def posted_int(request: HttpRequest, name: str, wrong: str) -> int:
    try:
        return int(request.POST.get(name, ""))
    except ValueError:
        raise PlannerError(wrong) from None
