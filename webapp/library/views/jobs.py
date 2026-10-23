from django.contrib import messages
from django.http import HttpRequest, HttpResponse, HttpResponseRedirect
from django.shortcuts import render
from django.views.decorators.http import require_GET

from ..models import Job
from ..services.jobs import get_job


def _forward_warnings(request: HttpRequest, job: Job) -> None:
    for warning in job.warnings:
        messages.warning(request, warning)


@require_GET
def job_detail(request: HttpRequest, job_id: str) -> HttpResponse:
    job = get_job(job_id, request.user)
    if job is None:
        return render(request, "library/job.html", {"job": None}, status=404)
    if job.status == Job.Status.DONE:  # finished before the page loaded, so there is nothing left to poll
        _forward_warnings(request, job)
        return HttpResponseRedirect(job.redirect_url)
    return render(request, "library/job.html", {"job": job})


@require_GET
def job_status(request: HttpRequest, job_id: str) -> HttpResponse:
    """HTMX poll: progress while active, a redirect when done, the error when failed."""
    job = get_job(job_id, request.user)
    if job is None:
        return HttpResponse(status=404)
    response = render(request, "library/partials/job_progress.html", {"job": job})
    if job.status == Job.Status.DONE:
        _forward_warnings(request, job)
        response["HX-Redirect"] = job.redirect_url
    return response
