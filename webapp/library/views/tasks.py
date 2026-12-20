from django.contrib import messages
from django.http import HttpRequest, HttpResponse, HttpResponseRedirect
from django.shortcuts import render
from django.views.decorators.http import require_GET

from ..services.task_progress import State, state_of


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
