import os
import typing as t

from django.conf import settings
from django.contrib.auth.decorators import login_not_required
from django.http import HttpRequest, JsonResponse
from django.http.response import HttpResponseBase
from django.middleware.csrf import CsrfViewMiddleware
from django.views.decorators.csrf import csrf_exempt
from strawberry.django.views import GraphQLView

from webapp.access import can_open

from ..access import USE_LIBRARY_API, may
from ..models import ApiToken
from .schema import schema


class AuthenticatedGraphQLView(GraphQLView):
    """Accepts an `Authorization: Token <key>` header (see `ApiToken`) or a logged-in session.

    The view is `csrf_exempt` so token requests (no cookies, so no CSRF risk) work;
    session requests are checked against CSRF here instead.
    """

    def dispatch(self, request: HttpRequest, *args: t.Any, **kwargs: t.Any) -> HttpResponseBase:
        header = request.META.get("HTTP_AUTHORIZATION", "")
        scheme, _, key = header.partition(" ")
        if scheme.lower() == "token":
            user = ApiToken.authenticate(key.strip())
            if user is None:
                return JsonResponse({"errors": [{"message": "Invalid or expired token"}]}, status=401)
            request.user = user
        elif request.user.is_authenticated and not settings.DEBUG:
            # GraphiQL (dev only) can't send a CSRF token.
            denied = CsrfViewMiddleware(lambda r: JsonResponse({})).process_view(
                request, super().dispatch, args, kwargs
            )
            if denied is not None:
                return denied
        if not request.user.is_authenticated:
            return JsonResponse({"errors": [{"message": "Authentication required"}]}, status=401)
        if not can_open(request.user, "library"):
            return JsonResponse({"errors": [{"message": "This account may not open the library"}]}, status=403)
        if not may(request.user, USE_LIBRARY_API):
            return JsonResponse({"errors": [{"message": "This account may not use the library's API"}]}, status=403)
        return super().dispatch(request, *args, **kwargs)


graphql_view = login_not_required(
    csrf_exempt(
        AuthenticatedGraphQLView.as_view(
            schema=schema,
            graphql_ide="graphiql" if os.environ.get("DJANGO_DEVELOPMENT") == "1" else None,
        )
    )
)
