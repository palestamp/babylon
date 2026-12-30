"""Who is calling the MCP endpoint: an OAuth access token (claude.ai) or an `ApiToken` (scripts)."""

import typing as t
from collections.abc import Iterable

from django.conf import settings
from django.contrib.auth.base_user import AbstractBaseUser
from django.http import HttpRequest, JsonResponse
from django.urls import reverse
from oauth2_provider.oauth2_backends import get_oauthlib_core

from library.models import ApiToken
from webapp.access import can_open

from .protocol import Caller

KNOWN_SCOPES = frozenset(t.cast(dict[str, str], settings.OAUTH2_PROVIDER["SCOPES"]))
READ_SCOPES = frozenset(scope for scope in KNOWN_SCOPES if scope.endswith(":read"))
RESOURCE_PATH = "library/mcp"  # the endpoint's path, which names the resource in the OAuth metadata


def authenticate(request: HttpRequest) -> Caller | None:
    """The caller behind the Authorization header, or None.

    `Bearer <access token>` carries the scopes the user granted; `Token <key>` (see `ApiToken`)
    reads everything and writes nothing. Sessions are not accepted: a browser cookie must never drive this endpoint.
    """
    scheme, _, credential = request.META.get("HTTP_AUTHORIZATION", "").partition(" ")
    scheme = scheme.lower()
    if scheme == "token":
        user = ApiToken.authenticate(credential.strip())
        return Caller(user, effective_scopes(user, READ_SCOPES)) if user else None
    if scheme == "bearer":
        valid, oauth_request = get_oauthlib_core().verify_request(request, scopes=[])
        if valid and oauth_request.user and oauth_request.user.is_active:
            granted = oauth_request.access_token.scope.split()
            return Caller(oauth_request.user, effective_scopes(oauth_request.user, granted))
    return None


def effective_scopes(user: AbstractBaseUser, granted: Iterable[str]) -> frozenset[str]:
    """What is left of the scopes `granted` to a token: those of apps `user` may open (a scope is `<app>:read` or
    `<app>:write`). The admin shows the same."""
    if not user.is_active:
        return frozenset()
    return frozenset(scope for scope in KNOWN_SCOPES.intersection(granted) if can_open(user, scope.partition(":")[0]))


def unauthorized(request: HttpRequest) -> JsonResponse:
    """401 that tells an MCP client where the OAuth metadata is, so it can start the login."""
    metadata = request.build_absolute_uri(reverse("oauth2_provider:oauth-resource-metadata-path", args=[RESOURCE_PATH]))
    response = JsonResponse(
        {"jsonrpc": "2.0", "id": None, "error": {"code": -32001, "message": "Authentication required"}}, status=401
    )
    response["WWW-Authenticate"] = f'Bearer resource_metadata="{metadata}"'
    return response
