"""A person's training settings (`Profile`): the body their maps draw, and their rest timer."""

from django.contrib.auth.models import User

from ..models import Profile
from .common import TrainingError


def body_of(user: User) -> str:
    """The body `user`'s maps draw (a `Profile.Body`): male until they choose otherwise."""
    return Profile.objects.of(user).values_list("body", flat=True).first() or Profile.Body.MALE


def set_body(user: User, body: str) -> None:
    """Draw `user`'s maps on `body` from now on."""
    if body not in Profile.Body.values:
        raise TrainingError("Choose the male or the female figure.")
    Profile.objects.update_or_create(user=user, defaults={"body": body})


RESTS = (30, 45, 60, 90, 120, 150, 180, 240, 300)  # seconds, to choose from


def rest_of(user: User) -> int | None:
    """How many seconds `user` rests after a set; None: no timer, until they choose one."""
    return Profile.objects.of(user).values_list("rest_seconds", flat=True).first()


def set_rest(user: User, seconds: int | None) -> None:
    if seconds is not None and seconds not in RESTS:
        raise TrainingError("Choose one of the rests listed.")
    Profile.objects.update_or_create(user=user, defaults={"rest_seconds": seconds})
