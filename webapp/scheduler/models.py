"""When the scheduled tasks run, and how the last run went. What they do is code: `<app>/scheduled.py`."""

from datetime import datetime, timedelta

from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Q
from django.utils import timezone


class ScheduledJob(models.Model):
    """One scheduled task: a row per task the code offers, made by `runner.register` and changed in the admin."""

    class Status(models.TextChoices):
        NEVER = "", "never ran"
        RUNNING = "running", "running"
        OK = "ok", "ok"
        FAILED = "failed", "failed"

    name = models.CharField(max_length=100, unique=True, editable=False)
    enabled = models.BooleanField(default=True, help_text="Off: it runs only when you ask for it ('Run now').")
    every_minutes = models.PositiveIntegerField(
        null=True, blank=True, validators=[MinValueValidator(1)], help_text="Run this often, or leave empty."
    )
    daily_at = models.TimeField(
        null=True,
        blank=True,
        help_text="Run once a day at this local time, or leave empty. A run missed while the app was down is made up.",
    )
    run_requested_at = models.DateTimeField(null=True, blank=True, editable=False)
    last_started = models.DateTimeField(null=True, blank=True, editable=False)
    last_finished = models.DateTimeField(null=True, blank=True, editable=False)
    last_status = models.CharField(
        max_length=10, choices=Status.choices, default=Status.NEVER, blank=True, editable=False
    )
    last_output = models.TextField(blank=True, editable=False)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.CheckConstraint(
                condition=Q(every_minutes__isnull=True, daily_at__isnull=False)
                | Q(every_minutes__isnull=False, every_minutes__gte=1, daily_at__isnull=True),
                name="scheduledjob_one_schedule",
                violation_error_message="Set either 'every minutes' or 'daily at', not both.",
            )
        ]

    def __str__(self) -> str:
        return self.name

    def next_run(self, now: datetime) -> datetime | None:
        """When it is due (a past time: it should have run already), or None when it is off. A daily one is due at the
        first such time after its last start, so a run missed while nothing was running is made up once."""
        if self.run_requested_at is not None:
            return self.run_requested_at
        if not self.enabled:
            return None
        if self.last_started is None:
            return now
        if self.every_minutes is not None:
            return self.last_started + timedelta(minutes=self.every_minutes)
        assert self.daily_at is not None  # (the constraint)
        tz = timezone.get_current_timezone()
        day = timezone.localdate(self.last_started)
        at = datetime.combine(day, self.daily_at, tzinfo=tz)
        return at if at > self.last_started else datetime.combine(day + timedelta(days=1), self.daily_at, tzinfo=tz)

    def is_due(self, now: datetime) -> bool:
        due = self.next_run(now)
        return due is not None and due <= now


class Heartbeat(models.Model):
    """One row: when the scheduler last looked for work, so the admin can tell that it has stopped."""

    seen_at = models.DateTimeField()
