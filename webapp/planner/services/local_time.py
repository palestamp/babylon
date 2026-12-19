"""Moments by the clock on the wall, in the planner's time zone."""

from datetime import UTC, datetime

from django.utils import timezone

from ..solver import clock


def local_clock(moment: datetime) -> str:
    """ "Tue 8 Dec 19:30"."""
    return clock(moment, timezone.get_current_timezone())


def floor_minute(moment: datetime) -> datetime:
    return moment.replace(second=0, microsecond=0)


def wall(moment: datetime) -> datetime:
    """What the clock on the wall says, without a time zone."""
    return timezone.localtime(moment).replace(tzinfo=None)


def on_wall(moment: datetime) -> datetime:
    """A local wall-clock time as a moment."""
    return moment.replace(tzinfo=timezone.get_current_timezone()).astimezone(UTC)
