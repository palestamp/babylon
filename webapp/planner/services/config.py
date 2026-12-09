"""The planner's global settings: a table you can edit on the settings page.

Each setting has a default (the environment variable where there is one) and an optional stored value that
wins over it. Everything here is a whole number; 0 turns the energy limits off."""

from dataclasses import dataclass

from django.conf import settings
from django.db import transaction

from ..models import Setting


@dataclass(frozen=True)
class Definition:
    key: str
    label: str
    unit: str
    help: str
    default: int
    minimum: int = 0


def definitions() -> list[Definition]:
    return [
        Definition(
            "max_block_minutes",
            "Longest block",
            "minutes",
            "The longest single block of a draining chain. 0 turns it off.",
            settings.PLANNER_MAX_BLOCK_MINUTES,
        ),
        Definition(
            "max_daily_minutes",
            "Daily budget",
            "minutes",
            "The most draining chain work in one day. Work and other fixed events don't use it. 0 turns it off.",
            settings.PLANNER_MAX_DAILY_MINUTES,
        ),
        Definition(
            "rest_minutes_per_hour",
            "Rest per hour",
            "minutes",
            "Rest a draining block earns before the next draining one, per hour of the block. 0 turns it off.",
            settings.PLANNER_REST_MINUTES_PER_HOUR,
        ),
        Definition(
            "full_block_minutes",
            "Rest cap",
            "minutes",
            "A long fixed event (such as Work) earns rest for at most this much, when there is no block limit.",
            120,
            minimum=5,
        ),
        Definition(
            "freeze_hours",
            "Freeze horizon",
            "hours",
            "Parts that start within this many hours keep their time (unless missed, or something of higher priority "
            "now sits there), so the near plan stays put. 0 turns it off.",
            0,
        ),
        Definition(
            "history_days",
            "History kept",
            "days",
            "What ended longer ago than this is deleted every night: completed chains, past events, old undo "
            "snapshots. A chain in progress is never deleted. 0 keeps everything.",
            30,
        ),
        Definition(
            "deadline_search_tries",
            "Deadline search",
            "orders",
            "How many chain orders are tried when a deadline would be missed. 0 keeps the priority order.",
            40,
        ),
    ]


def values() -> dict[str, int]:
    """Every setting: the stored value, or the default (one query)."""
    stored = dict(Setting.objects.values_list("key", "value"))
    return {d.key: stored.get(d.key, d.default) for d in definitions()}


def save(new: dict[str, int | None]) -> None:
    """Store the given values; None (or a value equal to the default) goes back to the default."""
    wanted = {d.key: d for d in definitions()}
    with transaction.atomic():
        for key, value in new.items():
            if key not in wanted:
                continue
            if value is None or value == wanted[key].default:
                Setting.objects.filter(key=key).delete()
            else:
                Setting.objects.update_or_create(key=key, defaults={"value": value})
