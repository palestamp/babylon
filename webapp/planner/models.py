from datetime import datetime, timedelta

from dateutil.rrule import rrulestr
from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
from django.db import models
from django.db.models import F, Q


class Series(models.Model):
    """Something on the calendar: a single event, a recurring stream, or a chain of ordered steps.

    Every series has a priority. The scheduler (`services/scheduler.py`) gives time to higher priorities
    first; a lower-priority event that collides is suppressed, a chain step moves to the next free slot.
    """

    class Kind(models.TextChoices):
        SINGLE = "single"
        RECURRING = "recurring"
        CHAIN = "chain"

    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    kind = models.CharField(max_length=10, choices=Kind)
    priority = models.IntegerField(default=0, help_text="Higher wins: it gets its time first.")
    color = models.CharField(
        max_length=7, default="#6c757d", validators=[RegexValidator(r"^#[0-9a-fA-F]{6}$", "Use a #rrggbb colour.")]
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
    min_gap_minutes = models.PositiveIntegerField(default=0, help_text="Minimum break between two steps.")
    allowed_weekdays = models.CharField(
        max_length=7,
        default="0123456",
        validators=[RegexValidator(r"^[0-6]{1,7}$", "Digits 0 (Monday) to 6 (Sunday).")],
        help_text="Digits 0 (Monday) to 6 (Sunday) on which a step may be placed.",
    )
    window_start = models.TimeField(null=True, blank=True, help_text="Steps start no earlier than this local time.")
    window_end = models.TimeField(null=True, blank=True, help_text="Steps end no later than this local time.")

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-priority", "created_at"]
        verbose_name_plural = "series"
        constraints = [
            models.CheckConstraint(
                condition=Q(kind="chain") | Q(start__isnull=False, duration_minutes__isnull=False),
                name="planner_series_event_has_start",
            ),
            models.CheckConstraint(
                condition=~Q(kind="recurring") | ~Q(rrule=""),
                name="planner_series_recurring_has_rrule",
            ),
            models.CheckConstraint(
                condition=Q(window_start__isnull=True)
                | Q(window_end__isnull=True)
                | Q(window_end__gt=F("window_start")),
                name="planner_series_window_in_one_day",
            ),
        ]

    def __str__(self) -> str:
        return self.title

    def clean(self) -> None:
        if self.kind != self.Kind.CHAIN and (self.start is None or self.duration_minutes is None):
            raise ValidationError("A single or recurring event needs a start and a duration.")
        if self.kind == self.Kind.RECURRING:
            if not self.rrule:
                raise ValidationError("A recurring event needs a rule.")
            try:
                rrulestr(self.rrule, dtstart=datetime(2000, 1, 1))
            except (ValueError, TypeError) as error:
                raise ValidationError(f"Invalid recurrence rule: {error}") from error
        if self.window_start and self.window_end and self.window_end <= self.window_start:
            raise ValidationError("The window must end after it starts, within one day.")


class Step(models.Model):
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
    done_at = models.DateTimeField(null=True, blank=True)

    # computed by the scheduler
    start = models.DateTimeField(null=True, blank=True, editable=False)
    end = models.DateTimeField(null=True, blank=True, editable=False)
    unplaceable = models.BooleanField(default=False, editable=False)

    # reserved for the Google Calendar sync
    google_event_id = models.CharField(max_length=1024, null=True, blank=True, unique=True, editable=False)
    google_etag = models.CharField(max_length=255, blank=True, editable=False)

    class Meta:
        ordering = ["series_id", "position"]
        constraints = [models.UniqueConstraint(fields=["series", "position"], name="planner_step_position_unique")]

    def __str__(self) -> str:
        return f"{self.series.title} #{self.position}: {self.title}"

    @property
    def length(self) -> timedelta:
        return timedelta(minutes=self.duration_minutes)

    def clean(self) -> None:
        if self.series_id and self.series.kind != Series.Kind.CHAIN:
            raise ValidationError("Steps belong to a chain.")


class Skip(models.Model):
    """One occurrence of a recurring series that you cancelled yourself (priority suppression is computed)."""

    series = models.ForeignKey(Series, on_delete=models.CASCADE, related_name="skips")
    original_start = models.DateTimeField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=["series", "original_start"], name="planner_skip_unique")]

    def __str__(self) -> str:
        return f"{self.series.title} skipped {self.original_start:%Y-%m-%d %H:%M}"
