import os

from django.contrib.auth.decorators import login_not_required
from django.http import HttpRequest, JsonResponse
from django.http.response import HttpResponseBase
from django.conf import settings
from django.middleware.csrf import CsrfViewMiddleware
from django.views.decorators.csrf import csrf_exempt
from rest_framework.authentication import TokenAuthentication  # type: ignore[import-untyped]
from rest_framework.exceptions import AuthenticationFailed  # type: ignore[import-untyped]
from strawberry.django.views import GraphQLView

from .schema import schema


class AuthenticatedGraphQLView(GraphQLView):
    """Accepts a DRF token or a logged-in session.

    The view is `csrf_exempt` so token requests (no cookies, so no CSRF risk) work;
    session requests are checked against CSRF here instead.
    """

    def dispatch(self, request: HttpRequest, *args, **kwargs) -> HttpResponseBase:  # type: ignore[override]
        try:
            auth = TokenAuthentication().authenticate(request)  # type: ignore[arg-type]
        except AuthenticationFailed:
            return JsonResponse({"errors": [{"message": "Invalid token"}]}, status=401)
        if auth:
            request.user = auth[0]
        elif request.user.is_authenticated and not settings.DEBUG:
            # GraphiQL (dev only) can't send a CSRF token.
            denied = CsrfViewMiddleware(lambda r: JsonResponse({})).process_view(
                request, super().dispatch, args, kwargs
            )
            if denied is not None:
                return denied
        if not request.user.is_authenticated:
            return JsonResponse(
                {"errors": [{"message": "Authentication required"}]}, status=401
            )
        return super().dispatch(request, *args, **kwargs)


graphql_view = login_not_required(
    csrf_exempt(
        AuthenticatedGraphQLView.as_view(
            schema=schema,
            graphql_ide="graphiql" if os.environ.get("DJANGO_DEVELOPMENT") == "1" else None,
        )
    )
)
