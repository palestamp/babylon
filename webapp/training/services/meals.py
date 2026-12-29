"""Asking for a meal's estimate: how many a person may ask for in a day, and when to ask again."""

from datetime import datetime, timedelta

from django.conf import settings
from django.contrib.auth.models import User
from django.db import transaction
from django.utils import timezone

from ..models import Meal, MealEstimate
from ..tasks import estimate_meal
from .common import TrainingError

# Longer than the slowest estimate takes: after it a pending meal was cut off, or the worker isn't running.
STUCK_AFTER = timedelta(minutes=10)


class LimitReached(TrainingError):
    """The person has asked for today's last estimate."""


def is_waiting(meal: Meal, now: datetime) -> bool:
    """Whether an estimate is still on its way (a stuck one isn't, so it can be asked for again)."""
    return meal.status == "pending" and meal.asked is not None and now - meal.asked < STUCK_AFTER


def used_today(user: User) -> int:
    return MealEstimate.objects.of(user).filter(requested_at__date=timezone.localdate()).count()


def request_estimate(meal: Meal) -> None:
    """Queue an estimate of `meal`, whatever it has now: the numbers stay until the new ones arrive. Does nothing while
    one is on its way."""
    now = timezone.now()
    with transaction.atomic():  # (it takes the write lock first, so two requests can't share the last place)
        meal.refresh_from_db(fields=["status", "asked"])
        if is_waiting(meal, now):
            return
        if used_today(meal.user) >= settings.AI_MEAL_DAILY_LIMIT:
            raise LimitReached(f"Today's limit of {settings.AI_MEAL_DAILY_LIMIT} AI estimates is reached.")
        attempt = MealEstimate.objects.create(user=meal.user, meal=meal, requested_at=now)
        meal.status, meal.asked, meal.assumptions = "pending", now, ""
        meal.save(update_fields=["status", "asked", "assumptions"])
        estimate_meal.enqueue(attempt.pk)
