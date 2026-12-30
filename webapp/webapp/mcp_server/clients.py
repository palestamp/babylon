"""The OAuth clients that connect to the MCP server, such as the claude.ai connector: made by an owner in the admin or with
`manage.py create_mcp_client`. People then log in through one, which gives it tokens for their account."""

from datetime import datetime, timedelta
from typing import Any

from django.conf import settings
from django.contrib.auth.base_user import AbstractBaseUser
from django.db import transaction
from django.db.models import F, QuerySet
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


def logins() -> QuerySet[Any]:
    """The refresh tokens nobody has revoked, each a login: the one that lasts longest first. Each is replaced by a new one
    when used, so `created` is when it was last refreshed."""
    tokens: QuerySet[Any] = get_refresh_token_model().objects.filter(revoked__isnull=True)
    longest = F("access_token__expires").desc(nulls_last=True)
    return tokens.select_related("application", "user", "access_token").order_by(longest, "-created")


def live_logins() -> QuerySet[Any]:
    """The logins that work: `state` in SQL."""
    return logins().filter(user__is_active=True, access_token__expires__gt=timezone.now() - LOGIN_KEPT)


def deadline(login: Any) -> datetime | None:
    """When a login ends unless it is refreshed before: the provider counts from the expiry of the access token made with
    it (`validate_refresh_token`), and refuses one whose access token is gone."""
    return login.access_token.expires + LOGIN_KEPT if login.access_token else None


def state(login: Any) -> str:
    """Whether a login works, in words."""
    until = deadline(login)
    if not login.user.is_active:
        return "off: the person can't log in"
    if until is None:
        return "broken: it can't be refreshed"
    return "works" if until > timezone.now() else "expired"


def unfinished_logins() -> QuerySet[Any]:
    """People let the app in, but it hasn't fetched its tokens yet (it has a minute or so)."""
    grants: QuerySet[Any] = get_grant_model().objects.filter(expires__gt=timezone.now())
    return grants.select_related("application")


def disconnect(client: Any, user: AbstractBaseUser | None = None) -> int:
    """End every login made through `client`, or only those of `user`; also those that don't work now but could again,
    such as a switched off account's. The app stays and can be logged in through again. Returns how many people had a
    login."""
    whose = {"application": client} | ({"user": user} if user else {})
    with transaction.atomic():
        refresh_tokens = get_refresh_token_model().objects.filter(revoked__isnull=True, **whose)
        people: int = refresh_tokens.values("user").distinct().count()
        get_grant_model().objects.filter(**whose).delete()  # a login half way through
        for token in refresh_tokens:
            token.revoke()  # with its access token
        for token in get_access_token_model().objects.filter(**whose):
            token.revoke()
    return people
