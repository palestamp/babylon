"""How the planner's tools write things down."""

from collections.abc import Iterable
from datetime import datetime

from django.utils import timezone

from ..models import Step


def zone() -> str:
    return str(timezone.get_current_timezone())


def when(moment: datetime | None) -> str:
    return "" if moment is None else f"{timezone.localtime(moment):%Y-%m-%d %H:%M}"


def span(start: datetime | None, end: datetime | None) -> str:
    return f"{when(start)}-{when(end)}"


def day_name(moment: datetime) -> str:
    return f"{timezone.localtime(moment):%a}"


def step_label(step: Step) -> str:
    return f"{step.position}. {step.title}"


def flags(*named: tuple[str, object]) -> str:
    """The names of what is so."""
    return ",".join(name for name, on in named if on)


def footer(lines: Iterable[str]) -> str:
    return "\n".join(["", *lines, f"times: {zone()}"])
