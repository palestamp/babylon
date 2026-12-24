"""Which apps an account may open: each app needs its permission (`<app>.open_<app>`), which a superuser has and anyone
else is granted in the admin. The library and the planner hold one person's data; in training each person sees only
their own, and the dictionaries' words are shared, what a person saves their own; Herodotus's timeline is shared by
whoever opens it. Enforced for pages by `AppAccessMiddleware`, for the GraphQL API by its view, for Herodotus's API by
its permission class and for MCP by the scopes a caller keeps (`mcp_server/auth.py`). Permission names only: the
project imports no app here."""

from django.contrib.auth.base_user import AbstractBaseUser
from django.contrib.auth.models import AnonymousUser, PermissionsMixin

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
