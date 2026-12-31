"""The planner's global settings: a table you can edit on the settings page.

Each setting has a default (the environment variable where there is one) and an optional stored value that
wins over it. Everything here is a whole number; 0 turns the energy limits off, and a flag is 1 (on) or 0 (off)."""

from dataclasses import dataclass

from django.conf import settings
from django.db import transaction

from ..models import Label, Setting

WORK_HOURS = "work_hours_label"  # the label that covers your working hours, by its pk: picked, not typed as a number

EVENT_GRAIN = "event_grain"


@dataclass(frozen=True)
class Definition:
    key: str
    label: str
    unit: str
    help: str
    default: int
    minimum: int = 0
    flag: bool = False  # on or off, a checkbox on the page

    def shown(self, value: int) -> str:
        if self.flag:
            return "on" if value else "off"
        return f"{value} {self.unit}"


def definitions() -> list[Definition]:
    return [
        Definition(
            "max_block_minutes",
            "Longest block",
            "minutes",
            "The longest a single part may be, in any chain. 0 turns it off.",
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
            "A block earns rest for at most this much of its length, and for no more than the longest block.",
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
            EVENT_GRAIN,
            "Grain on events",
            "",
            "The grainy clouds over the events of the week page, different every week. Off leaves the plain colours.",
            1,
            flag=True,
        ),
    ]


def values() -> dict[str, int]:
    """Every setting: the stored value, or the default (one query)."""
    stored = dict(Setting.objects.values_list("key", "value"))
    return {d.key: stored.get(d.key, d.default) for d in definitions()}


def work_hours() -> int | None:
    """The label that says when you work, if you picked one (it may be gone since)."""
    return Setting.objects.filter(key=WORK_HOURS).values_list("value", flat=True).first()


def set_work_hours(label: Label | None) -> None:
    if label is None:
        Setting.objects.filter(key=WORK_HOURS).delete()
    else:
        Setting.objects.update_or_create(key=WORK_HOURS, defaults={"value": label.pk})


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
