"""The stats tab: read-only, server-drawn; the script only says the number under the finger."""

from django.http import HttpRequest, HttpResponse
from django.shortcuts import render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from ..services import stats as service
from .common import lifter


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
            ("Macros", found.food or found.food_left_out),
        )
        if shown
    ]
    context = {
        "stats": found,
        "sections": sections,
        "exercises": found.exercises[: service.EXERCISES],
        "more_exercises": found.exercises[service.EXERCISES :],
        "length": length,
        "periods": service.PERIODS.items(),
    }
    return render(request, "training/stats.html", context)
