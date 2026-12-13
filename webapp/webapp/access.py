"""Which apps an account may open. Training is everyone's (each person sees only their own); the library and the
planner hold one person's data, so they need a permission, which a superuser has and anyone else is granted in the
admin. Enforced for pages by `AppAccessMiddleware`, for the GraphQL API by its view and for MCP by the scopes a caller
keeps (`mcp_server/auth.py`). Permission names only: the project imports no app here."""

from django.contrib.auth.base_user import AbstractBaseUser
from django.contrib.auth.models import AnonymousUser, PermissionsMixin

# app label -> the permission that opens it; an app not listed is open to every account
APP_PERMISSIONS = {
    "library": "library.open_library",
    "planner": "planner.open_planner",
}


def can_open(user: AbstractBaseUser | AnonymousUser, app: str) -> bool:
    """Whether `user` may use `app` (an app label, or a URL namespace, which is the same here)."""
    permission = APP_PERMISSIONS.get(app)
    return permission is None or (isinstance(user, PermissionsMixin) and user.has_perm(permission))
