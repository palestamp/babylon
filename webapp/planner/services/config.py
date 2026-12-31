"""The planner's global settings: a table you can edit on the settings page.

Each setting has a default (the environment variable where there is one) and an optional stored value that
wins over it. Everything here is a whole number; 0 turns the energy limits off, and a choice is the place of
what you picked among its options."""

from dataclasses import dataclass

from django.conf import settings
from django.db import transaction

from ..models import Label, Setting
from .clouds import DEPTHS, SIZES

WORK_HOURS = "work_hours_label"  # the label that covers your working hours, by its pk: picked, not typed as a number

MEETING_TITLES = "assistant_reads_meetings"  # stored (as 1): the assistant may read what your work meetings are called

LOOK = "event_"  # the settings of how events look in the week: a choice or a slider each, see `look`


@dataclass(frozen=True)
class Definition:
    key: str
    label: str
    unit: str
    help: str
    default: int
    minimum: int = 0
    options: tuple[tuple[str, str], ...] = ()  # of a choice: its name in the page's CSS, and what you read
    maximum: int | None = None  # of a slider
    ends: tuple[str, str] = ("", "")  # of a slider: what its least and its most mean

    def shown(self, value: int) -> str:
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
        "What is drawn over the colour of an event.",
        1,
        options=(("none", "None"), ("grain", "Grain"), ("whisper", "Whisper"), ("lines", "Thin lines")),
    ),
    Definition(
        "event_shape",
        "Where",
        "",
        "Clouds run on from one event into the next, and are different every week.",
        0,
        options=(
            ("clouds", "Clouds"),
            ("bottom", "From the bottom"),
            ("corner", "From the corner"),
            ("even", "All over"),
        ),
    ),
    Definition(
        "event_size",
        "Size of the clouds",
        f"of {SIZES}",
        "Many small clouds, or a few that reach over days.",
        4,
        minimum=1,
        maximum=SIZES,
        ends=("small", "large"),
    ),
    Definition(
        "event_depth",
        "Depth of the clouds",
        f"of {len(DEPTHS)}",
        "How far the noise goes from clear to dense: a soft haze, or clouds with dark peaks.",
        4,
        minimum=1,
        maximum=len(DEPTHS),
        ends=("shallow", "deep"),
    ),
    Definition(
        "event_hues",
        "Colours",
        "",
        "The colour of the event with two others beside it, or alone.",
        0,
        options=(("three", "Three hues"), ("one", "One colour")),
    ),
    Definition(
        "event_strength",
        "Strength",
        "",
        "How much of it shows.",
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
        *LOOKS,
    ]


def values() -> dict[str, int]:
    """Every setting: the stored value, or the default (one query)."""
    stored = dict(Setting.objects.values_list("key", "value"))
    found = {d.key: stored.get(d.key, d.default) for d in definitions()}
    return found | {d.key: d.default for d in LOOKS if not d.allows(found[d.key])}


def look() -> dict[str, str]:
    """How events look (one query): the name of what is picked, or the step of a slider, by `pattern`, `shape`, ..."""
    stored = values()
    return {d.key.removeprefix(LOOK): d.options[stored[d.key]][0] if d.options else str(stored[d.key]) for d in LOOKS}


def work_hours() -> int | None:
    """The label that says when you work, if you picked one (it may be gone since)."""
    return Setting.objects.filter(key=WORK_HOURS).values_list("value", flat=True).first()


def set_work_hours(label: Label | None) -> None:
    if label is None:
        Setting.objects.filter(key=WORK_HOURS).delete()
    else:
        Setting.objects.update_or_create(key=WORK_HOURS, defaults={"value": label.pk})


def assistant_reads_meetings() -> bool:
    return Setting.objects.filter(key=MEETING_TITLES, value=1).exists()


def set_assistant_reads_meetings(allowed: bool) -> None:
    if allowed:
        Setting.objects.update_or_create(key=MEETING_TITLES, defaults={"value": 1})
    else:
        Setting.objects.filter(key=MEETING_TITLES).delete()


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
