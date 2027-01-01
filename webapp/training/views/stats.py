"""The stats tab: read-only, server-drawn; the script only says the number under the finger."""

from collections.abc import Sequence
from itertools import groupby

from django.http import HttpRequest, HttpResponse
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from ..services import stats as service
from .common import lifter

OPEN_DAYS = 14  # of the "By day" table; the older ones are folded, a month each


def by_month(days: Sequence[service.FoodDay]) -> list[tuple[str, list[service.FoodDay]]]:
    return [(name, list(group)) for name, group in groupby(days, key=lambda one: f"{one.day:%B %Y}")]


@never_cache
@require_GET
def stats(request: HttpRequest) -> HttpResponse:
    default = next(iter(service.PERIODS))
    asked = request.GET.get("weeks", "")
    length = int(asked) if asked in {str(weeks) for weeks in service.PERIODS} else default
    found = service.stats(lifter(request), length)
    sections = [
        (name.lower(), name)
        for name, shown in (
            ("Training", found.training),
            ("Measurements", found.body or found.measures or found.photos),
            ("Macros", found.food_days),
        )
        if shown
    ]
    context = {
        "stats": found,
        "sections": sections,
        "exercises": found.exercises[: service.EXERCISES],
        "more_exercises": found.exercises[service.EXERCISES :],
        "food_days": found.food_days[:OPEN_DAYS],
        "older_food": by_month(found.food_days[OPEN_DAYS:]),
        "today": timezone.localdate(),
        "length": length,
        "periods": service.PERIODS.items(),
    }
    return render(request, "training/stats.html", context)
