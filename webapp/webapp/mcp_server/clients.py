"""The OAuth clients that connect to the MCP server, such as the claude.ai connector: made by an owner in the admin or with
`manage.py create_mcp_client`. People then log in through one, which gives it tokens for their account."""

from datetime import timedelta
from typing import Any

from django.conf import settings
from django.db import transaction
from django.db.models import QuerySet
from django.utils import timezone
from oauth2_provider.generators import generate_client_secret
from oauth2_provider.models import (
    get_access_token_model,
    get_application_model,
    get_grant_model,
    get_refresh_token_model,
)

# claude.ai (web, desktop, mobile) sends the user back here after they authorize a connector
CLAUDE_CALLBACKS = ("https://claude.ai/api/mcp/auth_callback", "https://claude.com/api/mcp/auth_callback")
SETUP = (
    "In claude.ai: Settings → Connectors → Add custom connector, then in Advanced settings enter the client ID and "
    "secret. Server URL: https://<your-host>/library/mcp"
)
LOGIN_KEPT = timedelta(seconds=settings.OAUTH2_PROVIDER["REFRESH_TOKEN_EXPIRE_SECONDS"])  # type: ignore[arg-type]  # a mixed dict


def new_client(name: str = "", redirect_uris: str = "\n".join(CLAUDE_CALLBACKS)) -> Any:
    """An unsaved client of the one kind the server takes."""
    application = get_application_model()
    return application(
        name=name,
        client_type=application.CLIENT_CONFIDENTIAL,
        authorization_grant_type=application.GRANT_AUTHORIZATION_CODE,
        redirect_uris=redirect_uris,
    )


def save_with_secret(client: Any) -> str:
    """Save a new client and return its secret, of which only the hash is stored."""
    secret: str = generate_client_secret()
    client.client_secret = secret  # hashed on save
    client.save()
    return secret


def live_logins() -> QuerySet[Any]:
    """The refresh tokens that still work, newest first. Each is replaced by a new one when used, so `created` is when the
    client was last active."""
    tokens: QuerySet[Any] = get_refresh_token_model().objects.filter(
        revoked__isnull=True, created__gt=timezone.now() - LOGIN_KEPT
    )
    return tokens.order_by("-created")


def disconnect(client: Any) -> int:
    """End every login made through `client`, which stays and can be logged in through again; returns how many people
    were connected."""
    with transaction.atomic():
        people = live_logins().filter(application=client).values("user").distinct().count()
        get_grant_model().objects.filter(application=client).delete()  # a login half way through
        for token in get_refresh_token_model().objects.filter(application=client, revoked__isnull=True):
            token.revoke()  # with its access token
        for token in get_access_token_model().objects.filter(application=client):
            token.revoke()
    return people
