"""Muscles: how recovered each muscle is (a body map and a table) and how many sets it got, this week and over
the last eight. Read-only and server-drawn: the map is SVG, the bars and the grid are HTML."""

from typing import Any

from django.contrib import messages
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from ..models import Profile
from ..services import body_map, muscle_load, profile, recovery
from ..services.common import TrainingError
from ..templatetags.training_extras import hours_until, when
from .common import lifter

BAR_SCALE = 25  # sets a full-width bar stands for


def _grid_level(count: float) -> int:
    """A week's sets in the bands of the evidence: 0, under 5, 5-10, 10-20 (the usual range), over 20."""
    low, high = muscle_load.WEEKLY_RANGE
    if count == 0:
        return 0
    if count < 5:
        return 1
    if count < low:
        return 2
    return 3 if count <= high else 4


def _percent(count: float) -> float:
    return min(count / BAR_SCALE, 1) * 100


def _status(state: recovery.MuscleState, overview: muscle_load.Overview) -> str:
    if state.ready_at is None:
        return "ready"
    return f"ready {when(state.ready_at, overview.now)} ({hours_until(state.ready_at, overview.now)})"


@require_http_methods(["GET"])
def muscles(request: HttpRequest) -> HttpResponse:
    user = lifter(request)
    overview = muscle_load.overview(user)
    body = profile.body_of(user)
    levels = {row.muscle: row.state.level for row in overview.rows}
    titles = {row.muscle: f"{row.label.capitalize()}: {_status(row.state, overview)}" for row in overview.rows}
    rows: list[dict[str, Any]] = [
        {
            "row": row,
            "status": _status(row.state, overview),
            "bar": f"{_percent(row.this_week):.1f}",
            "cells": [(count, _grid_level(count)) for count in row.history],
        }
        for row in overview.rows
    ]
    low, high = muscle_load.WEEKLY_RANGE
    return render(
        request,
        "training/muscles.html",
        {
            "overview": overview,
            "figures": body_map.figures(body, levels, titles),
            "body": body,
            "bodies": Profile.Body.choices,
            "rows": rows,
            "recovering": sorted((r for r in rows if not r["row"].state.ready), key=lambda r: r["row"].state.ready_at),
            "band_left": f"{_percent(low):.1f}",
            "band_width": f"{_percent(high) - _percent(low):.1f}",
            "weekly_range": muscle_load.WEEKLY_RANGE,
            "recovery_hours": recovery.RECOVERY_HOURS,
        },
    )


@require_http_methods(["POST"])
def body(request: HttpRequest) -> HttpResponse:
    """Choose the figure your maps draw (`Profile.body`)."""
    try:
        profile.set_body(lifter(request), request.POST.get("body", ""))
    except TrainingError as error:
        messages.warning(request, str(error))
    return redirect("training:muscles")
