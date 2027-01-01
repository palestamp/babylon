"""Global settings with optional overrides. Stored zero still means no block or retention
limit. A daily energy budget can now be literally zero, so that limit has its own sentinel."""

from dataclasses import dataclass

from django.conf import settings
from django.db import transaction

from ..models import Label, Setting
from ..solver import counted
from .clouds import DEPTHS, SIZES

UNLIMITED = -1  # only for the global daily budget, including a legacy environment default of 0
WORK_HOURS = "work_hours_label"  # the label that covers your working hours, by its pk: picked, not typed as a number

LOOK = "event_"  # the settings of how events look in the week: a choice or a slider each, see `look`


@dataclass(frozen=True)
class Definition:
    key: str
    label: str
    unit: str
    help: str  # "" when the page is clear without it; {value} is the value in words
    default: int
    minimum: int = 0
    step: int | None = None  # only multiples of this, counted from the minimum
    options: tuple[tuple[str, str], ...] = ()  # of a choice: its name in the page's CSS, and what you read
    maximum: int | None = None  # of a slider
    ends: tuple[str, str] = ("", "")  # of a slider: what its least and its most mean
    unbounded: int | None = None
    help_zero: str | None = None  # instead of `help`: when it is 0...
    help_unbounded: str | None = None  # ...or has no bound

    @property
    def unit_name(self) -> str:
        """One of what it is counted in."""
        return {"min": "minute", "hours": "hour", "days": "day"}.get(self.unit, "")

    def hint(self, value: int) -> str:
        """What a value does (the page follows what you type with the same texts, `settings.js`)."""
        if value == self.unbounded and self.help_unbounded is not None:
            return self.help_unbounded
        if value == 0 and self.help_zero is not None:
            return self.help_zero
        return self.help.replace("{value}", counted(value, self.unit_name))

    @property
    def switch_label(self) -> str:
        return "Keep indefinitely" if self.key == "history_days" else "Unlimited"

    def shown(self, value: int) -> str:
        if value == self.unbounded:
            return self.switch_label
        if value == 1 and self.unit in ("hours", "days"):
            return f"1 {self.unit[:-1]}"
        return self.options[value][1].lower() if self.options else f"{value} {self.unit}"

    def allows(self, value: int) -> bool:
        most = len(self.options) - 1 if self.options else self.maximum
        return self.minimum <= value and (most is None or value <= most)


# What is drawn over the colour of an event, put together from these (`planner.css`, "the look of events"). The numbers
# of the options are stored: add new ones at the end
LOOKS = (
    Definition(
        "event_pattern",
        "Pattern",
        "",
        "",
        1,
        options=(("none", "None"), ("grain", "Grain"), ("whisper", "Whisper"), ("lines", "Thin lines")),
    ),
    Definition(
        "event_shape",
        "Pattern placement",
        "",
        "Clouds extend across neighbouring blocks and change each week.",
        0,
        options=(
            ("clouds", "Clouds"),
            ("bottom", "Bottom"),
            ("corner", "Corner"),
            ("even", "Uniform"),
        ),
    ),
    Definition(
        "event_size",
        "Cloud size",
        f"of {SIZES}",
        "",
        4,
        minimum=1,
        maximum=SIZES,
        ends=("Small", "Large"),
    ),
    Definition(
        "event_depth",
        "Cloud depth",
        f"of {len(DEPTHS)}",
        "",
        4,
        minimum=1,
        maximum=len(DEPTHS),
        ends=("Subtle", "Deep"),
    ),
    Definition(
        "event_hues",
        "Colours",
        "",
        "",
        0,
        options=(("three", "Three colours"), ("one", "Single colour")),
    ),
    Definition(
        "event_strength",
        "Intensity",
        "",
        "",
        0,
        options=(("strong", "Strong"), ("medium", "Medium"), ("faint", "Faint")),
    ),
)

# Looks to start from: what each picks, by the names that `look` gives; what it leaves out stays as it is
PRESETS: tuple[tuple[str, dict[str, str]], ...] = (
    (
        "Big deep clouds",
        {"pattern": "grain", "shape": "clouds", "size": "5", "depth": "6", "hues": "three", "strength": "strong"},
    ),
    ("Clear", {"pattern": "none"}),
    ("Whisper from the corner", {"pattern": "whisper", "shape": "corner", "hues": "three", "strength": "strong"}),
)


def definitions() -> list[Definition]:
    return [
        Definition(
            "max_block_minutes",
            "Maximum block duration",
            "min",
            "The longest continuous block of project work the planner can schedule.",
            settings.PLANNER_MAX_BLOCK_MINUTES,
            minimum=1,
            unbounded=0,
        ),
        Definition(
            "freeze_hours",
            "Avoid rescheduling within",
            "hours",
            "The planner tries to keep blocks starting within the next {value} in place. "
            "Missed blocks and higher-priority work can still change the plan.",
            0,
            help_zero="The planner can reschedule upcoming work at any time.",
        ),
        Definition(
            "max_daily_minutes",
            "Daily energy budget",
            "min",
            "The maximum time you want to spend on draining activities each day. Overlapping time counts only once. "
            "Fixed activities can exceed the budget. You can set a different budget for a single day in Week.",
            settings.PLANNER_MAX_DAILY_MINUTES or UNLIMITED,
            unbounded=UNLIMITED,
            help_zero="The planner won't schedule draining work automatically. Fixed activities will remain. "
            "You can set a different budget for a single day in Week.",
        ),
        Definition(
            "rest_minutes_per_hour",
            "Rest per hour",
            "min",
            "Allow {value} of rest after each hour of draining activity. Rest is rounded up to the nearest 5 minutes.",
            settings.PLANNER_REST_MINUTES_PER_HOUR,
            help_zero="Draining activities can be scheduled directly after one another.",
        ),
        Definition(
            "max_rest_minutes",
            "Maximum rest duration",
            "min",
            "Rest never lasts longer than {value}, even after a long activity.",
            30,
            minimum=5,
            step=5,  # the solver's grid
        ),
        Definition(
            "history_days",
            "Keep history for",
            "days",
            "Completed projects, past events and undo history are deleted automatically after this period. "
            "Projects in progress are always preserved.",
            30,
            minimum=1,
            unbounded=0,
            help_unbounded="",
        ),
        *LOOKS,
    ]


def values() -> dict[str, int]:
    """Every setting: the stored value, or the default (one query)."""
    stored = dict(Setting.objects.values_list("key", "value"))
    found = {d.key: stored.get(d.key, d.default) for d in definitions()}
    return found | {d.key: d.default for d in LOOKS if not d.allows(found[d.key])}


def look(stored: dict[str, int] | None = None) -> dict[str, str]:
    """How events look (one query, unless the values are at hand): the name of what is picked, or the step of a slider,
    by `pattern`, `shape`, ..."""
    stored = stored or values()
    return {d.key.removeprefix(LOOK): d.options[stored[d.key]][0] if d.options else str(stored[d.key]) for d in LOOKS}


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
