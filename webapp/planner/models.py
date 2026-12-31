from collections.abc import Sequence
from datetime import datetime, timedelta

from dateutil.rrule import rrulestr
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator, RegexValidator
from django.db import models
from django.db.models import F, Q

from . import palette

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
        "all time", default=False, help_text="It covers all time, except that of the labels you leave out."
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
        help_text="Mentally draining: subject to the energy limits (block length, daily budget, rest after a block).",
    )
    show_on_year = models.BooleanField(
        default=False,
        help_text="Show it on the year view, like a chain (single and recurring events; chains are always there).",
    )
    color = models.CharField(max_length=7, default=palette.DEFAULT, validators=[COLOR])

    # chain: where it may go (empty: anywhere)
    label = models.ForeignKey(
        Label,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="chains",
        help_text="The chain is planned only in the time this label covers.",
    )

    # single and recurring: the first occurrence and how long each lasts
    start = models.DateTimeField(null=True, blank=True)
    duration_minutes = models.PositiveIntegerField(null=True, blank=True)
    rrule = models.CharField(
        max_length=500,
        blank=True,
        help_text="RFC 5545 rule, e.g. FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR (recurring only).",
    )
    until = models.DateTimeField(null=True, blank=True, help_text="Last start of a bound stream; empty is unbound.")

    # chain: where its steps may be placed
    not_before = models.DateTimeField(null=True, blank=True, help_text="The chain does not start before this.")
    deadline = models.DateTimeField(null=True, blank=True, help_text="The chain should be finished by this.")
    spread = models.BooleanField(
        default=False,
        help_text="Spread the steps evenly from the earliest start to the deadline (needs a deadline).",
    )
    depends_on = models.ManyToManyField(
        "self",
        symmetrical=False,
        related_name="followers",
        blank=True,
        limit_choices_to={"kind": "chain"},
        help_text="The chain starts after these chains are finished (as planned).",
    )
    allowed_weekdays = models.CharField(
        max_length=7,
        default="0123456",
        validators=[RegexValidator(r"^[0-6]{1,7}$", "Digits 0 (Monday) to 6 (Sunday).")],
        help_text="Digits 0 (Monday) to 6 (Sunday) on which a step may be placed.",
    )

    on_work_calendar = models.BooleanField(
        "Sync to work calendar",
        default=False,
        help_text="Its planned work for the next two weeks is put in your work calendar, and follows what you change there.",
    )  # (chains only: `services/work_projects.py`)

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
            raise ValidationError("A single or recurring event needs a start and a duration.")
        if self.kind == self.Kind.RECURRING:
            if not self.rrule:
                raise ValidationError("A recurring event needs an rrule, such as FREQ=WEEKLY;BYDAY=MO,WE.")
            check_rule(self.rrule)
        if self.kind != self.Kind.CHAIN and self.label_id is not None:
            raise ValidationError({"label": "Only a chain has a label."})
        if self.deadline and self.not_before and self.deadline <= self.not_before:
            raise ValidationError(DEADLINE_TOO_EARLY)
        if self.spread and (self.kind != self.Kind.CHAIN or self.deadline is None):
            raise ValidationError("Spreading steps evenly needs a chain with a deadline.")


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
    not_before = models.DateTimeField(null=True, blank=True, help_text="The step is placed no earlier than this.")
    deadline = models.DateTimeField(null=True, blank=True, help_text="The step should be finished by this.")
    done_at = models.DateTimeField(null=True, blank=True)
    splittable = models.BooleanField(default=False, help_text="May be cut into parts that fill several gaps.")
    min_part_minutes = models.PositiveIntegerField(
        default=DEFAULT_MIN_PART_MINUTES, validators=[MinValueValidator(5)], help_text="Shortest part of a split step."
    )
    amount = models.PositiveIntegerField(
        null=True,
        blank=True,
        validators=[MinValueValidator(1)],
        help_text="How much the whole step is in its own unit, like 100 (pages).",
    )
    unit = models.CharField(
        max_length=20,
        blank=True,
        help_text='What it is counted in, like "pages": you say how many you did, not minutes.',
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
            raise ValidationError("Steps belong to a chain.")
        if self.deadline and self.not_before and self.deadline <= self.not_before:
            raise ValidationError(DEADLINE_TOO_EARLY)
        if self.splittable and self.min_part_minutes > self.duration_minutes:
            raise ValidationError("The shortest part can't be longer than the step.")
        if self.amount is None and self.unit:
            raise ValidationError({"amount": f"Say how many {self.unit} the step has."})
        if self.amount is not None and not self.unit:
            raise ValidationError({"unit": "Say what the amount counts, like pages."})
        if self.pk:
            done = sum((p.end - p.start for p in self.parts.filter(done_at__isnull=False)), timedelta())
            if self.length < done:
                raise ValidationError("The step is shorter than the time already done.")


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

    pinned_at = models.DateTimeField(
        null=True, blank=True, editable=False, help_text="When you put it there: newer than a change in your calendar?"
    )

    class Meta:
        ordering = ["step_id", "index"]
        constraints = [models.UniqueConstraint(fields=["step", "index"], name="planner_part_index_unique")]

    def __str__(self) -> str:
        return f"{self.step} part {self.index + 1}"

    @property
    def length(self) -> timedelta:
        return self.end - self.start


class BusyTime(models.Model):
    """An event that keeps your work calendar busy. Google gives its time (`services/work_sync.py`), and decides which
    there are; what it is called comes from your work laptop, if one is connected (`services/laptop.py`)."""

    series = models.ForeignKey(
        Series, on_delete=models.CASCADE, related_name="busy_times", limit_choices_to={"kind": "busy"}
    )
    start = models.DateTimeField()
    end = models.DateTimeField()
    google_id = models.CharField(max_length=1024, blank=True, help_text="Empty: read before events were told apart.")
    uid = models.CharField(max_length=1024, blank=True, help_text="Its iCalendar id, shared by a whole series.")
    link = models.CharField(max_length=2048, blank=True, help_text="Opens it in Google Calendar.")
    title = models.CharField(max_length=500, blank=True)
    location = models.CharField(max_length=500, blank=True)

    class Meta:
        ordering = ["start", "end"]
        constraints = [
            models.UniqueConstraint(
                fields=["series", "google_id"], condition=~Q(google_id=""), name="planner_busy_time_google_unique"
            ),
            models.CheckConstraint(condition=Q(end__gt=F("start")), name="planner_busy_time_has_length"),
        ]

    def __str__(self) -> str:
        return f"{self.series.title} {self.start:%Y-%m-%d %H:%M}-{self.end:%Y-%m-%d %H:%M}"


class WorkBlock(models.Model):
    """The event in your work calendar that stands for one part of a project (`services/work_projects.py`). What both sides
    last agreed on is kept apart from what was sent and what was seen, to tell who changed something. No part of undo: it
    says how things are in the other calendar. So it names its part by number, as undo makes parts anew."""

    part_id = models.PositiveBigIntegerField(unique=True)
    uid = models.CharField(
        max_length=1024, blank=True, help_text="Its iCalendar id; empty: the laptop has not made it."
    )
    title = models.CharField(max_length=500, blank=True)  # as last sent
    notes = models.TextField(blank=True)
    agreed_start = models.DateTimeField(null=True, blank=True)
    agreed_end = models.DateTimeField(null=True, blank=True)
    # one change at a time is under way, until the calendar shows it
    sent_start = models.DateTimeField(null=True, blank=True)
    sent_end = models.DateTimeField(null=True, blank=True)
    sent_at = models.DateTimeField(null=True, blank=True)
    written = models.BooleanField(default=False, help_text="The laptop has saved what was sent.")
    removed_at = models.DateTimeField(null=True, blank=True, help_text="When the laptop deleted it.")
    # where the calendar has it: what Google lists, else what the laptop says
    seen_start = models.DateTimeField(null=True, blank=True)
    seen_end = models.DateTimeField(null=True, blank=True)
    changed_at = models.DateTimeField(null=True, blank=True, help_text="When it last changed in Google.")
    listed = models.BooleanField(default=False, help_text="Google lists it (not one that is marked as free).")
    missing_since = models.DateTimeField(null=True, blank=True, help_text="When Google stopped listing it.")
    vouched = models.BooleanField(default=False, help_text="Google doesn't list it, but the laptop has it.")
    absent = models.BooleanField(default=False, help_text="The laptop doesn't have it.")
    problem = models.CharField(max_length=500, blank=True, help_text="Why the laptop can't change it.")
    refused = models.CharField(max_length=500, blank=True, help_text="Why Babylon didn't follow a change.")

    def __str__(self) -> str:
        return f"{self.title} (part {self.part_id})"


class KeptFree(models.Model):
    """Time you cleared by deleting a project's event in your work calendar: no project goes there, or the same work would
    be planned right back."""

    start = models.DateTimeField()
    end = models.DateTimeField()

    class Meta:
        ordering = ["start"]
        verbose_name_plural = "time kept free"

    def __str__(self) -> str:
        return f"{self.start:%Y-%m-%d %H:%M}-{self.end:%Y-%m-%d %H:%M}"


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


class LabelTime(models.Model):
    """Time a label covers: once, or repeating (with an `rrule`). It is moved, skipped and resized like an event, but takes
    no time: it only says where the label's chains may go."""

    label = models.ForeignKey(
        Label, on_delete=models.CASCADE, related_name="times", limit_choices_to={"all_time": False}
    )
    start = models.DateTimeField()
    duration_minutes = models.PositiveIntegerField()
    rrule = models.CharField(max_length=500, blank=True, help_text="RFC 5545 rule; empty: once.")
    until = models.DateTimeField(null=True, blank=True, help_text="The last start; empty is unbound.")

    class Meta:
        ordering = ["label_id", "start", "pk"]

    def __str__(self) -> str:
        return self.label.name

    @property
    def repeats(self) -> bool:
        return bool(self.rrule)

    def clean(self) -> None:
        if self.rrule:
            check_rule(self.rrule)
        if self.label_id and self.label.all_time:
            raise ValidationError(f'"{self.label}" covers all time, so it has no times of its own.')


class LabelTimeSkip(models.Model):
    """One occurrence of a label's time that you changed: left out, or moved or resized this once (like `Skip`)."""

    time = models.ForeignKey(LabelTime, on_delete=models.CASCADE, related_name="skips")
    original_start = models.DateTimeField()
    moved_to = models.DateTimeField(null=True, blank=True, help_text="Empty: left out.")
    duration_minutes = models.PositiveIntegerField(null=True, blank=True, help_text="Empty: its usual length.")

    class Meta:
        constraints = [models.UniqueConstraint(fields=["time", "original_start"], name="planner_label_skip_unique")]

    def __str__(self) -> str:
        return f"{self.time} {self.original_start:%Y-%m-%d %H:%M}"


class LabelTimeRetime(models.Model):
    """Another time for "this and following" occurrences of a label's time (like `SeriesRetime`)."""

    time = models.ForeignKey(LabelTime, on_delete=models.CASCADE, related_name="retimes")
    effective_from = models.DateTimeField()
    shift_minutes = models.IntegerField(default=0)
    duration_minutes = models.PositiveIntegerField()

    class Meta:
        ordering = ["time_id", "effective_from"]
        constraints = [models.UniqueConstraint(fields=["time", "effective_from"], name="planner_label_retime_unique")]

    def __str__(self) -> str:
        return f"{self.time} from {self.effective_from:%Y-%m-%d %H:%M}: {self.shift_minutes:+d} min"


class Setting(models.Model):
    """One global planner setting you changed (see `services/config.py`); no row means the default."""

    key = models.CharField(max_length=60, unique=True)
    value = models.IntegerField(validators=[MinValueValidator(0)])

    def __str__(self) -> str:
        return f"{self.key} = {self.value}"


class DayBudget(models.Model):
    """One local day whose daily budget (`max_daily_minutes`) is its own, more or less than usual; no row means the
    usual budget. 0 means no draining chain work that day."""

    date = models.DateField(unique=True)
    minutes = models.PositiveIntegerField()

    class Meta:
        ordering = ["date"]

    def __str__(self) -> str:
        return f"{self.date:%Y-%m-%d}: {self.minutes} min"


class GoogleSync(models.Model):
    """Where reading a Google calendar stands. Two rows at most: the one with your invitations
    (`services/google_sync.py`), and your work calendar (`busy`, `services/work_sync.py`)."""

    calendar_id = models.CharField(max_length=255)
    busy = models.BooleanField(default=False, help_text="The work calendar: only its times are read.")
    sync_token = models.CharField(max_length=1024, blank=True, help_text="Empty: the next sync reads everything.")
    synced_at = models.DateTimeField(null=True, blank=True, help_text="The last sync that worked.")
    tried_at = models.DateTimeField(null=True, blank=True, help_text="The last sync, whether it worked or not.")
    error = models.TextField(blank=True, help_text="Why the last sync failed; empty when it worked.")

    def __str__(self) -> str:
        return f"Google Calendar {self.calendar_id}"


class WorkLaptop(models.Model):
    """The app on your work laptop that says what your meetings are called (`services/laptop.py`). One at most. Only the
    hash of its key is stored."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    key_hash = models.CharField(max_length=64, unique=True, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    seen_at = models.DateTimeField(null=True, blank=True, help_text="When it last reported.")
    version = models.PositiveIntegerField(default=0, help_text="Of the app.")
    error = models.CharField(max_length=500, blank=True, help_text="Why it couldn't read the calendar.")
    refreshed_at = models.DateTimeField(
        null=True, blank=True, help_text="When it was last told to refresh Apple Calendar."
    )
    refresh_error = models.CharField(max_length=500, blank=True, help_text="Why it couldn't do that.")

    def __str__(self) -> str:
        return f"Work laptop of {self.user}"


class Revision(models.Model):
    """The planner as it was before one of your changes (see `services/history.py`): what undo puts back."""

    created = models.DateTimeField(auto_now_add=True)
    label = models.CharField(max_length=200)
    data = models.TextField(editable=False)

    class Meta:
        ordering = ["-id"]

    def __str__(self) -> str:
        return f"{self.created:%Y-%m-%d %H:%M} {self.label}"
