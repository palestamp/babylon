"""What a library account may do. Opening the library at all is `library.open_library` (`webapp/access.py`); the
rest are model permissions, bundled into two groups (migration `0036_roles`):

- "Library visitor" browses the catalogue: books, covers, works, search; no reading data, no stats, no edits.
- "Library tenant" also adds and edits books and works (never deletes them) and keeps their own reviews, work reads
  and lists, with their own reading stats.

A superuser (the owner) has every permission. Reviews, work reads and lists are each person's own, the owner's
included: no one sees another's."""

from typing import Any

from django.contrib.auth.models import PermissionsMixin, User
from django.core.exceptions import PermissionDenied
from django.http import HttpRequest

from webapp.access import can_open

ADD_BOOK = "library.add_book"
CHANGE_BOOK = "library.change_book"
DELETE_BOOK = "library.delete_book"
ADD_WORK = "library.add_work"
CHANGE_WORK = "library.change_work"
DELETE_WORK = "library.delete_work"
KEEP_READING = "library.keep_reading"  # own reviews, work reads and lists, and the reading stats
VIEW_LIBRARY_STATS = "library.view_library_stats"  # cost, size, backlog and the reading budget
USE_LIBRARY_API = "library.use_library_api"  # GraphQL, on the page and as an MCP tool

VISITOR_GROUP = "Library visitor"
TENANT_GROUP = "Library tenant"
GROUPS = {
    VISITOR_GROUP: ("open_library",),
    TENANT_GROUP: ("open_library", "add_book", "change_book", "add_work", "change_work", "keep_reading"),
}


def may(user: Any, permission: str) -> bool:
    """Whether `user` (any request user, anonymous included) holds `permission`."""
    return isinstance(user, PermissionsMixin) and user.has_perm(permission)


def api_refusal(user: Any) -> str | None:
    """Why `user` may not use the GraphQL API; None when they may."""
    if not can_open(user, "library"):
        return "This account may not open the library"
    return None if may(user, USE_LIBRARY_API) else "This account may not use the library's API"


def person(request: HttpRequest) -> User:
    """The signed-in account (`LoginRequiredMiddleware` lets no one else in), typed for writing their rows."""
    if not isinstance(request.user, User):
        raise PermissionDenied
    return request.user


def reader(user: Any) -> int | None:
    """Whose reading data `user` sees: their own pk if they keep reading, else None (no one's)."""
    return user.pk if may(user, KEEP_READING) else None
