import os

from django.contrib.auth.decorators import login_not_required
from django.http import HttpRequest, JsonResponse
from django.http.response import HttpResponseBase
from django.views.decorators.csrf import csrf_exempt
from rest_framework.authentication import TokenAuthentication  # type: ignore[import-untyped]
from rest_framework.exceptions import AuthenticationFailed  # type: ignore[import-untyped]
from strawberry.django.views import GraphQLView

from .schema import schema


class AuthenticatedGraphQLView(GraphQLView):
    """Accepts a DRF token (like the books JSON API) or a logged-in session."""

    def dispatch(self, request: HttpRequest, *args, **kwargs) -> HttpResponseBase:  # type: ignore[override]
        try:
            auth = TokenAuthentication().authenticate(request)  # type: ignore[arg-type]
        except AuthenticationFailed:
            return JsonResponse({"errors": [{"message": "Invalid token"}]}, status=401)
        if auth:
            request.user = auth[0]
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
