"""What every training view needs."""

from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied
from django.http import HttpRequest

from ..models import Exercise
from ..services import planning


def lifter(request: HttpRequest) -> User:
    """The person signed in, whose plan and log the page shows. Every page is behind the login
    (`LoginRequiredMiddleware`), so there is one."""
    user = request.user
    if not isinstance(user, User):
        raise PermissionDenied
    return user


def exercise_named(request: HttpRequest, name: str, kind: str) -> Exercise:
    """The exercise a form names (`planning.exercise_for`: added or brought back only if the person may)."""
    return planning.exercise_for(lifter(request), name, kind)
