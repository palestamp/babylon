"""What every training view needs."""

from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied
from django.http import HttpRequest


def lifter(request: HttpRequest) -> User:
    """The person signed in, whose plan and log the page shows. Every page is behind the login
    (`LoginRequiredMiddleware`), so there is one."""
    user = request.user
    if not isinstance(user, User):
        raise PermissionDenied
    return user
