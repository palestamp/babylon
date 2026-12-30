"""Asking for a meal's estimate: how many a person may ask for in a day, and when to ask again."""

from datetime import date, datetime, time, timedelta

from django.conf import settings
from django.contrib.auth.models import User
from django.db import transaction
from django.db.models import F, Q, QuerySet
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


def day_start(day: date) -> datetime:
    """The first moment of a local day. Compare `requested_at` with it, not with its date: that reads every row."""
    return timezone.make_aware(datetime.combine(day, time.min))


def used_today(user: User) -> int:
    today = timezone.localdate()
    return (
        MealEstimate.objects.of(user)
        .filter(requested_at__gte=day_start(today), requested_at__lt=day_start(today + timedelta(days=1)))
        .count()
    )


def overdue(now: datetime) -> Q:
    """Attempts still "waiting" though any estimate would have arrived: cut off, or the worker isn't running."""
    return Q(outcome="waiting", requested_at__lte=now - STUCK_AFTER)


def awaited() -> Q:
    """Attempts whose meal still waits for them: not asked again, corrected by hand or deleted since."""
    return Q(meal__status="pending", meal__asked=F("requested_at"))


def stuck(now: datetime) -> QuerySet[MealEstimate]:
    return MealEstimate.objects.filter(overdue(now), awaited())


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
