from collections.abc import Sequence
from datetime import datetime, timedelta

from dateutil.rrule import rrulestr
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator, RegexValidator
from django.db import models
from django.db.models import F, Q

from . import palette
from .solver import counted

DEFAULT_MIN_PART_MINUTES = 30
DEADLINE_TOO_EARLY = "The deadline must be after the earliest start."
COLOR = RegexValidator(r"^#[0-9a-fA-F]{6}$", "Use a #rrggbb colour.")


def check_rule(rule: str) -> None:
    try:
        rrulestr(rule, dtstart=datetime(2000, 1, 1))
    except (ValueError, TypeError) as error:
        raise ValidationError(f"The recurrence rule is not valid: {error}") from error


class CheckedInClean(models.Model):
    """`clean()` says what the check constraints hold, in words and without a query for each. The database still enforces
    them; validating them too would say everything twice."""

    class Meta:
        abstract = True

    def get_constraints(self) -> list[tuple[type[models.Model], Sequence[models.BaseConstraint]]]:
        return [
            (model, [c for c in constraints if not isinstance(c, models.CheckConstraint)])
            for model, constraints in super().get_constraints()
        ]


class Label(models.Model):
    """A name for time that says where the chains assigned to it (`Series.label`) may go. It is no series: it takes no time,
    and labels may lie over each other. It covers the times it is given (`LabelTime`), or (`all_time`) everything but the
    times of the labels `outside`. All time has the label "default": the one of a chain without a label, not stored."""

    DEFAULT = "default"

    name = models.CharField(max_length=60, unique=True)
    color = models.CharField(max_length=7, default=palette.DEFAULT, validators=[COLOR])
    all_time = models.BooleanField(
        "all time", default=False, help_text="You can exclude hours covered by other schedules."
    )
    outside = models.ManyToManyField(
        "self",
        symmetrical=False,
        related_name="left_out_by",
        blank=True,
        verbose_name="except",
        limit_choices_to={"all_time": False},
    )

    class Meta:
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name


# the rows of `Series.imported`
IMPORTED = Q(google_event_id__isnull=False) | Q(kind="busy")


class Series(CheckedInClean):
    """Something on the calendar: a single event, a recurring stream, or a chain of ordered steps.

    Every series has a priority. The solver (`planner/solver/`) leaves events at their time, also when they
    overlap, and puts chain steps into the time around them.
    """

    class Kind(models.TextChoices):
        SINGLE = "single"
        RECURRING = "recurring"
        CHAIN = "chain"
        BUSY = "busy"  # your work calendar (`services/work_calendar.py`): one row, its events are `BusyTime`s

    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    kind = models.CharField(max_length=10, choices=Kind)
    priority = models.IntegerField(default=0, help_text="Higher wins: it gets its time first.")
    draining = models.BooleanField(
        default=False,
        help_text="Counts towards your daily energy budget and requires rest before the next draining activity.",
    )
    show_on_year = models.BooleanField("Show in year view", default=False)
    color = models.CharField(max_length=7, default=palette.DEFAULT, validators=[COLOR])

    # chain: where it may go (empty: anywhere)
    label = models.ForeignKey(
        Label,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="chains",
        help_text="The planner can only schedule this project's steps during these hours.",
    )

    # single and recurring: the first occurrence and how long each lasts
    start = models.DateTimeField(null=True, blank=True)
    duration_minutes = models.PositiveIntegerField(null=True, blank=True)
    rrule = models.CharField(
        max_length=500,
        blank=True,
        help_text="Use an RFC 5545 rule. For example, FREQ=WEEKLY;BYDAY=MO,WE repeats every Monday and Wednesday.",
    )
    until = models.DateTimeField(null=True, blank=True, help_text="Leave blank to repeat indefinitely.")

    # chain: where its steps may be placed
    not_before = models.DateTimeField(null=True, blank=True)
    deadline = models.DateTimeField(null=True, blank=True)
    spread = models.BooleanField(
        default=False,
        help_text="Distribute work across the available time until the deadline. Requires a deadline.",
    )
    depends_on = models.ManyToManyField(
        "self",
        symmetrical=False,
        related_name="followers",
        blank=True,
        limit_choices_to={"kind": "chain"},
    )
    allowed_weekdays = models.CharField(
        max_length=7,
        default="0123456",
        validators=[RegexValidator(r"^[0-6]{1,7}$", "Digits 0 (Monday) to 6 (Sunday).")],
        help_text="Digits 0 (Monday) to 6 (Sunday) on which a step may be placed.",
    )

    # imported from Google Calendar (`services/google_sync.py`): Google owns its time, title and changed
    # occurrences, so the planner shows it read-only; only priority, draining, colour and show_on_year are yours
    google_event_id = models.CharField(max_length=1024, null=True, blank=True, unique=True, editable=False)
    google_url = models.URLField(max_length=1024, blank=True, editable=False)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-priority", "created_at"]
        verbose_name_plural = "series"
        # who may open the planner app at all (`webapp/access.py`); superusers have every permission
        permissions = [("open_planner", "Can open the planner")]
        constraints = [
            models.CheckConstraint(
                condition=Q(kind__in=["chain", "busy"]) | Q(start__isnull=False, duration_minutes__isnull=False),
                name="planner_series_event_has_start",
            ),
            models.CheckConstraint(
                condition=~Q(kind="recurring") | ~Q(rrule=""),
                name="planner_series_recurring_has_rrule",
            ),
            models.CheckConstraint(
                condition=Q(deadline__isnull=True) | Q(not_before__isnull=True) | Q(deadline__gt=F("not_before")),
                name="planner_series_deadline_after_start",
            ),
            models.CheckConstraint(
                condition=Q(kind="chain") | Q(label__isnull=True), name="planner_series_only_chains_have_labels"
            ),
        ]

    def __str__(self) -> str:
        return self.title

    @property
    def imported(self) -> bool:
        """From Google Calendar (an invitation, or the work calendar): change it there, not here."""
        return self.google_event_id is not None or self.kind == self.Kind.BUSY

    def clean(self) -> None:
        by_rule = self.kind in (self.Kind.SINGLE, self.Kind.RECURRING)
        if by_rule and (self.start is None or self.duration_minutes is None):
            raise ValidationError("Enter the event duration." if self.start else "Enter the event start date.")
        if self.kind == self.Kind.RECURRING:
            if not self.rrule:
                raise ValidationError("Enter a recurrence rule or select another repeat option.")
            check_rule(self.rrule)
        if self.kind != self.Kind.CHAIN and self.label_id is not None:
            raise ValidationError({"label": "Only projects use availability schedules."})
        if self.deadline and self.not_before and self.deadline <= self.not_before:
            raise ValidationError(DEADLINE_TOO_EARLY)
        if self.spread and (self.kind != self.Kind.CHAIN or self.deadline is None):
            raise ValidationError("Set a deadline to spread work evenly.")


class Step(CheckedInClean):
    """One step of a chain: ordered, never skipped. `start`/`end` are the scheduler's output."""

    series = models.ForeignKey(
        Series, on_delete=models.CASCADE, related_name="steps", limit_choices_to={"kind": "chain"}
    )
    position = models.PositiveIntegerField(help_text="1 is the first step.")
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    duration_minutes = models.PositiveIntegerField(default=60)
    pinned_not_before = models.DateTimeField(
        null=True, blank=True, help_text="Not before this time (set it to move the step and its tail later)."
    )
    not_before = models.DateTimeField(null=True, blank=True)
    deadline = models.DateTimeField(null=True, blank=True)
    done_at = models.DateTimeField(null=True, blank=True)
    splittable = models.BooleanField(
        default=False, help_text="The planner can divide this step into shorter blocks to fit the available time."
    )
    min_part_minutes = models.PositiveIntegerField(default=DEFAULT_MIN_PART_MINUTES, validators=[MinValueValidator(5)])
    amount = models.PositiveIntegerField(
        null=True,
        blank=True,
        validators=[MinValueValidator(1)],
        help_text="Enter the total for this step, such as 100 pages.",
    )
    unit = models.CharField(
        max_length=20,
        blank=True,
        help_text="Log progress in pages, exercises or another unit. The planner uses the estimated duration to schedule the work.",
    )

    # computed by the scheduler: the span of its parts (see StepPart) and whether it fits anywhere
    start = models.DateTimeField(null=True, blank=True, editable=False)
    end = models.DateTimeField(null=True, blank=True, editable=False)
    unplaceable = models.BooleanField(default=False, editable=False)
    late = models.BooleanField(default=False, editable=False)  # placed, but after its deadline

    class Meta:
        ordering = ["series_id", "position"]
        constraints = [
            models.UniqueConstraint(fields=["series", "position"], name="planner_step_position_unique"),
            models.CheckConstraint(
                condition=Q(deadline__isnull=True) | Q(not_before__isnull=True) | Q(deadline__gt=F("not_before")),
                name="planner_step_deadline_after_start",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.series.title} #{self.position}: {self.title}"

    @property
    def length(self) -> timedelta:
        return timedelta(minutes=self.duration_minutes)

    def clean(self) -> None:
        if self.series_id and self.series.kind != Series.Kind.CHAIN:
            raise ValidationError("Only projects have steps.")
        if self.deadline and self.not_before and self.deadline <= self.not_before:
            raise ValidationError(DEADLINE_TOO_EARLY)
        if self.splittable and self.min_part_minutes > self.duration_minutes:
            raise ValidationError("The minimum block duration can't exceed the step duration.")
        if self.amount is None and self.unit:
            raise ValidationError({"amount": "Enter the total number of units."})
        if self.amount is not None and not self.unit:
            raise ValidationError({"unit": "Enter a unit, such as pages or exercises."})
        if self.pk:
            done = sum((p.end - p.start for p in self.parts.filter(done_at__isnull=False)), timedelta())
            if self.length < done:
                minutes = int(done.total_seconds() // 60)
                raise ValidationError(
                    {
                        "duration_minutes": f"You've already completed {counted(minutes, 'minute')} of work. "
                        f"The duration must be at least {counted(minutes, 'minute')}."
                    }
                )


class StepPart(models.Model):
    """One placed piece of a step: a step that isn't split has exactly one. Each part is its own calendar event."""

    step = models.ForeignKey(Step, on_delete=models.CASCADE, related_name="parts")
    index = models.PositiveSmallIntegerField()
    start = models.DateTimeField()
    end = models.DateTimeField()
    done_at = models.DateTimeField(null=True, blank=True)
    amount = models.PositiveIntegerField(
        null=True, blank=True, editable=False, help_text="How much of its step's amount was done in it, once finished."
    )
    pinned = models.BooleanField(
        default=False,
        editable=False,
        help_text="You put this part here (drag or move to): the planner never moves it until you unpin it.",
    )
    no_room = models.BooleanField(
        default=False,
        editable=False,
        help_text="It doesn't fit before later work you pinned: it takes no time, and start and end only show it.",
    )  # computed by the scheduler

    # reserved for the Google Calendar sync
    google_event_id = models.CharField(max_length=1024, null=True, blank=True, unique=True, editable=False)
    google_etag = models.CharField(max_length=255, blank=True, editable=False)

    class Meta:
        ordering = ["step_id", "index"]
        constraints = [models.UniqueConstraint(fields=["step", "index"], name="planner_part_index_unique")]

    def __str__(self) -> str:
        return f"{self.step} part {self.index + 1}"

    @property
    def length(self) -> timedelta:
        return self.end - self.start


class BusyTime(models.Model):
    """Time your work calendar says you are busy, and nothing more: free/busy access gives no title and no id. Rewritten
    by every read (`services/work_sync.py`); the times of a series neither overlap nor touch."""

    series = models.ForeignKey(
        Series, on_delete=models.CASCADE, related_name="busy_times", limit_choices_to={"kind": "busy"}
    )
    start = models.DateTimeField()
    end = models.DateTimeField()

    class Meta:
        ordering = ["start"]
        constraints = [
            models.UniqueConstraint(fields=["series", "start"], name="planner_busy_time_unique"),
            models.CheckConstraint(condition=Q(end__gt=F("start")), name="planner_busy_time_has_length"),
        ]

    def __str__(self) -> str:
        return f"{self.series.title} {self.start:%Y-%m-%d %H:%M}-{self.end:%Y-%m-%d %H:%M}"


class Skip(models.Model):
    """One occurrence of a recurring series that you changed yourself: cancelled, or (with `moved_to`) held at
    another time this once."""

    series = models.ForeignKey(Series, on_delete=models.CASCADE, related_name="skips")
    original_start = models.DateTimeField()
    moved_to = models.DateTimeField(null=True, blank=True, help_text="Empty: the occurrence is cancelled.")
    duration_minutes = models.PositiveIntegerField(
        null=True, blank=True, help_text="Empty: the occurrence keeps the series' length."
    )

    class Meta:
        constraints = [models.UniqueConstraint(fields=["series", "original_start"], name="planner_skip_unique")]

    def __str__(self) -> str:
        if self.moved_to:
            return f"{self.series.title} {self.original_start:%Y-%m-%d %H:%M} moved to {self.moved_to:%Y-%m-%d %H:%M}"
        return f"{self.series.title} skipped {self.original_start:%Y-%m-%d %H:%M}"


class SeriesRetime(models.Model):
    """A change of time for "this and following" occurrences of a recurring series: every occurrence whose rule
    start (the key, what `Skip.original_start` also uses) is `effective_from` or later starts `shift_minutes`
    of wall-clock time away from it and lasts `duration_minutes`. The latest one that applies wins."""

    series = models.ForeignKey(Series, on_delete=models.CASCADE, related_name="retimes")
    effective_from = models.DateTimeField()
    shift_minutes = models.IntegerField(default=0)
    duration_minutes = models.PositiveIntegerField()

    class Meta:
        ordering = ["series_id", "effective_from"]
        constraints = [models.UniqueConstraint(fields=["series", "effective_from"], name="planner_retime_unique")]

    def __str__(self) -> str:
        return f"{self.series.title} from {self.effective_from:%Y-%m-%d %H:%M}: {self.shift_minutes:+d} min"


class GivenTime(models.Model):
    """A time that something has besides its own row: of an event (`EventTime`) or of a label (`LabelTime`)."""

    start = models.DateTimeField()
    duration_minutes = models.PositiveIntegerField()
    rrule = models.CharField(max_length=500, blank=True, help_text="An RFC 5545 rule. Without one it happens once.")
    until = models.DateTimeField(null=True, blank=True, help_text="The last start. Without one it repeats forever.")

    class Meta:
        abstract = True

    @property
    def repeats(self) -> bool:
        return bool(self.rrule)

    def clean(self) -> None:
        if self.rrule:
            check_rule(self.rrule)


class ChangedOccurrence(models.Model):
    """One occurrence of a `GivenTime` that you changed: left out, or moved or resized this once (like `Skip`)."""

    original_start = models.DateTimeField()
    moved_to = models.DateTimeField(null=True, blank=True, help_text="Empty: left out.")
    duration_minutes = models.PositiveIntegerField(null=True, blank=True, help_text="Empty: its usual length.")

    class Meta:
        abstract = True


class ChangedTime(models.Model):
    """Another time for "this and following" occurrences of a `GivenTime` (like `SeriesRetime`)."""

    effective_from = models.DateTimeField()
    shift_minutes = models.IntegerField(default=0)
    duration_minutes = models.PositiveIntegerField()

    class Meta:
        abstract = True


class EventTime(GivenTime):
    """Another time of a recurring event, besides the one in its `Series` row: gym on Tue and Thu at 20:00 (the series),
    and on Sat at 17:00 (this). It always repeats. What you change of it is its own, the rest is the event's."""

    series = models.ForeignKey(
        Series, on_delete=models.CASCADE, related_name="times", limit_choices_to={"kind": "recurring"}
    )
    rrule = models.CharField(max_length=500, help_text="An RFC 5545 rule.")

    class Meta:
        ordering = ["series_id", "start", "pk"]

    def __str__(self) -> str:
        return self.series.title

    def clean(self) -> None:
        super().clean()
        if self.series_id and (self.series.kind != Series.Kind.RECURRING or self.series.imported):
            raise ValidationError("Only repeating events that aren't synced can have more than one time.")


class EventTimeSkip(ChangedOccurrence):
    time = models.ForeignKey(EventTime, on_delete=models.CASCADE, related_name="skips")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["time", "original_start"], name="planner_event_time_skip_unique")
        ]

    def __str__(self) -> str:
        return f"{self.time} {self.original_start:%Y-%m-%d %H:%M}"


class EventTimeRetime(ChangedTime):
    time = models.ForeignKey(EventTime, on_delete=models.CASCADE, related_name="retimes")

    class Meta:
        ordering = ["time_id", "effective_from"]
        constraints = [
            models.UniqueConstraint(fields=["time", "effective_from"], name="planner_event_time_retime_unique")
        ]

    def __str__(self) -> str:
        return f"{self.time} from {self.effective_from:%Y-%m-%d %H:%M}: {self.shift_minutes:+d} min"


class LabelTime(GivenTime):
    """Time a label covers: once, or repeating (with an `rrule`). It is moved, skipped and resized like an event, but takes
    no time: it only says where the label's chains may go."""

    label = models.ForeignKey(
        Label, on_delete=models.CASCADE, related_name="times", limit_choices_to={"all_time": False}
    )

    class Meta:
        ordering = ["label_id", "start", "pk"]

    def __str__(self) -> str:
        return self.label.name

    def clean(self) -> None:
        super().clean()
        if self.label_id and self.label.all_time:
            raise ValidationError(f'"{self.label}" covers all time, so it has no times of its own.')


class LabelTimeSkip(ChangedOccurrence):
    time = models.ForeignKey(LabelTime, on_delete=models.CASCADE, related_name="skips")

    class Meta:
        constraints = [models.UniqueConstraint(fields=["time", "original_start"], name="planner_label_skip_unique")]

    def __str__(self) -> str:
        return f"{self.time} {self.original_start:%Y-%m-%d %H:%M}"


class LabelTimeRetime(ChangedTime):
    time = models.ForeignKey(LabelTime, on_delete=models.CASCADE, related_name="retimes")

    class Meta:
        ordering = ["time_id", "effective_from"]
        constraints = [models.UniqueConstraint(fields=["time", "effective_from"], name="planner_label_retime_unique")]

    def __str__(self) -> str:
        return f"{self.time} from {self.effective_from:%Y-%m-%d %H:%M}: {self.shift_minutes:+d} min"


class Setting(models.Model):
    """One global planner setting you changed (see `services/config.py`); no row means the default."""

    key = models.CharField(max_length=60, unique=True)
    value = models.IntegerField(validators=[MinValueValidator(-1)])  # -1 is an unlimited daily budget

    def __str__(self) -> str:
        return f"{self.key} = {self.value}"


class DayBudget(models.Model):
    """One local day whose daily budget (`max_daily_minutes`) is its own, more or less than usual; no row means the
    usual budget. NULL is unlimited. Zero allows no automatic draining work."""

    date = models.DateField(unique=True)
    minutes = models.PositiveIntegerField(null=True, blank=True)

    class Meta:
        ordering = ["date"]

    def __str__(self) -> str:
        amount = "Unlimited" if self.minutes is None else f"{self.minutes} min"
        return f"{self.date:%Y-%m-%d}: {amount}"


class GoogleSync(models.Model):
    """Where reading a Google calendar stands. Two rows at most: the one with your invitations
    (`services/google_sync.py`), and your work calendar (`busy`, `services/work_sync.py`)."""

    calendar_id = models.CharField(max_length=255)
    busy = models.BooleanField(default=False, help_text="The work calendar: only when it is busy is read.")
    sync_token = models.CharField(max_length=1024, blank=True, help_text="Empty: the next sync reads everything.")
    synced_at = models.DateTimeField(null=True, blank=True, help_text="The last sync that worked.")
    tried_at = models.DateTimeField(null=True, blank=True, help_text="The last sync, whether it worked or not.")
    error = models.TextField(blank=True, help_text="Why the last sync failed; empty when it worked.")

    def __str__(self) -> str:
        return f"Google Calendar {self.calendar_id}"


class Revision(models.Model):
    """The planner as it was before one of your changes (see `services/history.py`): what undo puts back."""

    created = models.DateTimeField(auto_now_add=True)
    label = models.CharField(max_length=200)
    data = models.TextField(editable=False)

    class Meta:
        ordering = ["-id"]

    def __str__(self) -> str:
        return f"{self.created:%Y-%m-%d %H:%M} {self.label}"
