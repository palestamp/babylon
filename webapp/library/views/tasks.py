from django.contrib import messages
from django.contrib.auth.decorators import permission_required
from django.http import HttpRequest, HttpResponse, HttpResponseRedirect
from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.http import require_GET, require_POST

from ..access import ADD_BOOK, reader
from ..services import task_progress
from ..services.task_progress import State, state_of
from ..tasks import add_book


def _forward_warnings(request: HttpRequest, state: State) -> None:
    for warning in state.warnings:
        messages.warning(request, warning)


@require_GET
def task_detail(request: HttpRequest, progress_id: str) -> HttpResponse:
    state = state_of(progress_id, request.user)
    if state is None:
        return render(request, "library/task.html", {"state": None}, status=404)
    if state.is_done:  # finished before the page loaded, so there is nothing left to poll
        _forward_warnings(request, state)
        return HttpResponseRedirect(state.redirect_url)
    return render(request, "library/task.html", {"state": state})


@require_POST
@permission_required(ADD_BOOK, raise_exception=True)
def task_retry(request: HttpRequest, progress_id: str) -> HttpResponse:
    """Run a failed book creation again, with what was submitted then."""
    state = state_of(progress_id, request.user)
    if state is None:
        return HttpResponse(status=404)
    task_progress.retry(state.progress, add_book, state.result.args[1], reader(request.user))
    return HttpResponseRedirect(reverse("library:task_detail", args=(progress_id,)))


@require_GET
def task_status(request: HttpRequest, progress_id: str) -> HttpResponse:
    """HTMX poll: progress while active, a redirect when done, the error when failed."""
    state = state_of(progress_id, request.user)
    if state is None:
        return HttpResponse(status=404)
    response = render(request, "library/partials/task_progress.html", {"state": state})
    if state.is_done:
        _forward_warnings(request, state)
        response["HX-Redirect"] = state.redirect_url
    return response
