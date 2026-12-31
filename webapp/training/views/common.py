"""What every training view needs."""

from typing import Any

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


def exercise_named(request: HttpRequest, named: dict[str, Any]) -> Exercise:
    """The exercise a valid `AddExerciseForm` (`named`: its data) names (`planning.exercise_for`: added or brought back only if the person may)."""
    return planning.exercise_for(lifter(request), named["name"], named["kind"] or Exercise.Kind.WEIGHTED, named["load"])
