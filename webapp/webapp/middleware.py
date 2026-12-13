from collections.abc import Callable
from typing import Any

from django.core.exceptions import PermissionDenied
from django.db import connection
from django.http import HttpRequest, HttpResponse

from .access import can_open

HEALTH_PATH = "/healthz"


class HealthCheckMiddleware:
    """Answer ``/healthz`` before anything else runs.

    Sits first in ``MIDDLEWARE`` so probes from the container healthcheck skip host validation,
    the HTTPS redirect and login. Returns 200 if the database answers, 503 otherwise.
    """

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        if request.path != HEALTH_PATH:
            return self.get_response(request)
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1")
                cursor.fetchone()
        except Exception:
            return HttpResponse("database unavailable", status=503, content_type="text/plain")
        return HttpResponse("ok", content_type="text/plain")


class AppAccessMiddleware:
    """Refuse (403) a page of an app the signed-in account may not open (`webapp.access`).

    Sits after ``LoginRequiredMiddleware``, so the user is known. The app is the URL's namespace. Views marked
    ``login_not_required`` (the GraphQL API) authenticate on their own and check access themselves.
    """

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        return self.get_response(request)

    def process_view(
        self, request: HttpRequest, view_func: Callable[..., HttpResponse], view_args: Any, view_kwargs: Any
    ) -> None:
        if not getattr(view_func, "login_required", True):
            return
        match = request.resolver_match
        if match is not None and match.namespaces and not can_open(request.user, match.namespaces[0]):
            raise PermissionDenied
