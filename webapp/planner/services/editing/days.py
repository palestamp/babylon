"""A day's own energy budget: more or less draining activity than the usual `max_daily_minutes` on that one day."""

from datetime import date

from ...models import DayBudget
from .. import config
from ..scheduler import settle
from .common import MAX_LENGTH, PlannerError


def set_day_budget(day: date, minutes: int | None, *, unlimited: bool = False) -> None:
    """No minutes restores the default unless the user explicitly chose Unlimited."""
    if minutes is not None and not 0 <= minutes <= MAX_LENGTH:
        raise PlannerError("Enter a budget from 0 to 1440 minutes.")
    wanted = config.UNLIMITED if unlimited else minutes
    if wanted is None or wanted == config.values()["max_daily_minutes"]:
        if not DayBudget.objects.filter(date=day).delete()[0]:
            raise PlannerError("This day already uses the default budget.")
    else:
        DayBudget.objects.update_or_create(date=day, defaults={"minutes": None if unlimited else minutes})
    settle()
