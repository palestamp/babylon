"""What every training view needs."""

from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied
from django.http import HttpRequest

from ..access import ADD_EXERCISE, CHANGE_EXERCISE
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
    """The exercise a form names, added to the catalogue if the person may add exercises and brought back from the
    archive if they may change exercises (else TrainingError)."""
    user = lifter(request)
    return planning.find_or_create_exercise(
        name, kind, may_create=user.has_perm(ADD_EXERCISE), may_restore=user.has_perm(CHANGE_EXERCISE)
    )
