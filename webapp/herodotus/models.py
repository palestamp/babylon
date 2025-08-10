from django.db import models
from django.db.models import Q
from django.core.exceptions import ValidationError


class SearchableQuerySet(models.QuerySet):
    def in_view(self, start_date, end_date):
        return self.filter(
            (
                Q(
                    event_type__in=[
                        Event.EVENT_TYPE_CONTINUOUS,
                        Event.EVENT_TYPE_BACKGROUND,
                    ]
                )
                & Q(end_timestamp__gte=start_date)
                & Q(start_timestamp__lte=end_date)
            )
            | (
                Q(event_type=Event.EVENT_TYPE_INSTANT)
                & Q(start_timestamp__gte=start_date)
                & Q(start_timestamp__lte=end_date)
            )
        )


class Event(models.Model):
    EVENT_TYPE_CONTINUOUS = "continuous"
    EVENT_TYPE_INSTANT = "instant"
    EVENT_TYPE_BACKGROUND = "background"

    EVENT_TYPE_CHOICES = [
        (EVENT_TYPE_CONTINUOUS, "Continuous"),
        (EVENT_TYPE_INSTANT, "Instant"),
        (EVENT_TYPE_BACKGROUND, "Background"),
    ]

    event_type = models.CharField(
        max_length=20, choices=EVENT_TYPE_CHOICES, default=EVENT_TYPE_CONTINUOUS
    )
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    start_timestamp = models.DateTimeField()
    end_timestamp = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = models.Manager()
    search = SearchableQuerySet.as_manager()

    class Meta:
        ordering = ["start_timestamp"]

    def clean(self):
        # For instant events, end_timestamp should be None
        if self.event_type == self.EVENT_TYPE_INSTANT:
            if self.end_timestamp is not None:
                raise ValidationError("Instant events should not have an end timestamp")

        # For continuous and background events, end_timestamp is required
        elif self.event_type in [
            self.EVENT_TYPE_CONTINUOUS,
            self.EVENT_TYPE_BACKGROUND,
        ]:
            if not self.end_timestamp:
                raise ValidationError(
                    "Continuous and background events require an end timestamp"
                )
            if self.start_timestamp > self.end_timestamp:
                raise ValidationError("Start timestamp must be before end timestamp")

    def __str__(self):
        return f"{self.title} ({self.start_timestamp.date()})"
