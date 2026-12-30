"""Which apps an account may open: each app needs its permission (`<app>.open_<app>`), which a superuser has and anyone
else is granted in the admin. The library and the planner hold one person's data; in training each person sees only
their own, and the dictionaries' words are shared, what a person saves their own; Herodotus's timeline is shared by
whoever opens it. Enforced for pages by `AppAccessMiddleware`, for the GraphQL API by its view, for Herodotus's API by
its permission class and for MCP by the scopes a caller keeps (`mcp_server/auth.py`). Permission names only: the
project imports no app here."""

from django.contrib.auth.base_user import AbstractBaseUser
from django.contrib.auth.models import AnonymousUser, PermissionsMixin, User

# app label -> the permission that opens it; an app not listed is open to every account
APP_PERMISSIONS = {
    "library": "library.open_library",
    "planner": "planner.open_planner",
    "training": "training.open_training",
    "lexicon": "lexicon.open_lexicon",
    "herodotus": "herodotus.open_herodotus",
}


def can_open(user: AbstractBaseUser | AnonymousUser, app: str) -> bool:
    """Whether `user` may use `app` (an app label, or a URL namespace, which is the same here)."""
    permission = APP_PERMISSIONS.get(app)
    return permission is None or (isinstance(user, PermissionsMixin) and user.has_perm(permission))


def opened_by(user: User) -> list[tuple[str, list[str]]]:
    """Each app an active account that isn't an owner may open, with what gives it: role names and "direct". `can_open`
    said from the grants themselves; prefetch `groups__permissions__content_type` and
    `user_permissions__content_type` when asking about many people."""
    grants = [(group.name, group.permissions.all()) for group in user.groups.all()]
    grants.append(("direct", user.user_permissions.all()))
    held = [
        (source, {f"{p.content_type.app_label}.{p.codename}" for p in permissions}) for source, permissions in grants
    ]
    found = []
    for app, needed in APP_PERMISSIONS.items():
        sources = [source for source, names in held if needed in names]
        if sources:
            found.append((app, sources))
    return found
