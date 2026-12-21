"""A day's own daily budget: more or less draining chain work than the usual `max_daily_minutes` on that one day."""

from datetime import date

from ...models import DayBudget
from .. import config
from ..scheduler import settle
from .common import MAX_LENGTH, PlannerError


def set_day_budget(day: date, minutes: int | None) -> None:
    """Give `day` a budget of `minutes` (0: no draining chain work that day), or the usual one back with None. A
    budget equal to the usual one is the usual one: it follows the setting when that changes."""
    if minutes is not None and not 0 <= minutes <= MAX_LENGTH:
        raise PlannerError("A day's budget is between 0 and 1440 minutes.")
    if minutes is None or minutes == config.values()["max_daily_minutes"]:
        if not DayBudget.objects.filter(date=day).delete()[0]:
            raise PlannerError("That day already has the usual budget.")
    else:
        DayBudget.objects.update_or_create(date=day, defaults={"minutes": minutes})
    settle()
