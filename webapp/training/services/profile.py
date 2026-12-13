"""A person's training settings (`Profile`): for now, the body their maps draw."""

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
