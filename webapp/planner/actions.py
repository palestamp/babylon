"""What every writing view needs: undo, the report of what moved, and saying why something is refused."""

from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from datetime import datetime
from functools import wraps

from django.contrib import messages
from django.db import transaction
from django.db.models import Model, QuerySet
from django.http import Http404, HttpRequest, HttpResponse, HttpResponseRedirect, JsonResponse
from django.shortcuts import get_object_or_404
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_http_methods

from .models import Revision
from .services import changes, history
from .services.changes import Row
from .services.editing import PlannerError
from .solver import quoted

View = Callable[..., HttpResponse]
_SAID = "planner_change"  # where a view leaves its own words for the message
EDITOR = "X-Planner-Editor"  # sent by a form that stays open, with what was typed, when it can't be saved


class Unsaved(Exception):
    """Nothing was saved: what is wrong, by the name of the field ("" is the form as a whole)."""

    def __init__(self, errors: dict[str, str]) -> None:
        super().__init__(" ".join(errors.values()))
        self.errors = errors


def changing(request: HttpRequest, sentence: str, *details: str) -> None:
    """Say what the change is, in place of the action's label, and what else is known of it."""
    setattr(request, _SAID, (sentence, *details))


def _tell(request: HttpRequest, response: HttpResponse, label: str, revision: Revision | None, rows: list[Row]) -> None:
    """One message: the change, what it did to the plan, and Undo. Nothing to take back and nothing moved: silence."""
    said: tuple[str, ...] = getattr(request, _SAID, ())
    if revision is None and not rows and not said:
        return
    first, *details = said or (label[:1].upper() + label[1:] if revision is not None else "Plan updated",)
    where = response.get("Location", "")
    context = {
        "said": [f"{first.rstrip('.')}.", *details, *changes.headline(rows)],
        "revision": revision,
        "next": where if where.startswith("/planner/") else "",
        "rows": rows,
    }
    messages.info(request, render_to_string("planner/partials/undo_message.html", context, request))


def reports_changes(view: View) -> View:
    """After something that isn't undone itself (Undo, a sync), tell what became of the steps."""

    @wraps(view)
    def wrapper(request: HttpRequest, *args: object, **kwargs: object) -> HttpResponse:
        before = changes.states()
        response = view(request, *args, **kwargs)
        _tell(request, response, "", None, changes.compare(before, changes.states()))
        return response

    return wrapper


def undoable(label: str) -> Callable[[View], View]:
    """Make a change you can undo: what you had before is kept, and the page says what changed, with an Undo button."""

    def decorate(view: View) -> View:
        @wraps(view)
        def wrapper(request: HttpRequest, *args: object, **kwargs: object) -> HttpResponse:
            if request.method != "POST":
                return view(request, *args, **kwargs)
            try:
                with history.recorded(label) as change:
                    before = changes.states()
                    response = view(request, *args, **kwargs)
                    rows = changes.compare(before, changes.states())
            except Unsaved as unsaved:
                return JsonResponse(unsaved.errors, status=422)
            _tell(request, response, label, change.revision, rows)
            return response

        return wrapper

    return decorate


def action(label: str, *, form: bool = False) -> Callable[[View], View]:
    """A view that changes the planner: undoable as `label`, and it says what changed. POST only, unless it also shows
    a `form`."""

    def decorate(view: View) -> View:
        return require_http_methods(["GET", "POST"] if form else ["POST"])(undoable(label)(view))

    return decorate


@contextmanager
def refusals(request: HttpRequest) -> Iterator[None]:
    """A change that isn't allowed is a warning on the page, not an error, and leaves nothing behind. A form that stays
    open (`EDITOR`) says it itself."""
    try:
        with transaction.atomic():
            yield
    except PlannerError as error:
        refuse(request, {"": str(error)})


def refuse(request: HttpRequest, errors: dict[str, str]) -> None:
    """Say what is wrong with what was posted: beside the fields of a form that stays open, else on the page."""
    if EDITOR in request.headers:
        raise Unsaved(errors)
    messages.warning(request, " ".join(errors.values()))


def warn_overlaps(request: HttpRequest, titles: Sequence[str]) -> None:
    if titles:
        messages.warning(request, f"Overlaps with {quoted(titles)}.")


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
        raise PlannerError("This event is no longer scheduled at that time.")
    return original


def posted_int(request: HttpRequest, name: str, wrong: str) -> int:
    try:
        return int(request.POST.get(name, ""))
    except ValueError:
        raise PlannerError(wrong) from None
