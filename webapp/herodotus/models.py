from typing import Any, Self

from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.db.models.query import QuerySet

from .datetime_ext import HistoricalDateTime
from .query_parser import parse_query
from .schemas import EventsSearchParams


class SearchableQuerySet(QuerySet["Event"]):
    def in_view(self, start_date: HistoricalDateTime, end_date: HistoricalDateTime) -> Self:
        return self.filter(
            (
                Q(event_type=Event.EVENT_TYPE_CONTINUOUS)
                & Q(end_timestamp__gte=start_date.key)
                & Q(start_timestamp__lte=end_date.key)
            )
            | (
                Q(event_type=Event.EVENT_TYPE_INSTANT)
                & Q(start_timestamp__gte=start_date.key)
                & Q(start_timestamp__lte=end_date.key)
            )
        )

    def min_duration(self, duration: int) -> Self:
        """Minimum duration in minutes"""
        return self.exclude(
            Q(event_type=Event.EVENT_TYPE_CONTINUOUS) & Q(end_timestamp__lt=models.F("start_timestamp") + duration)
        )

    def search_query(self, query: str) -> Self:
        """Advanced query parser supporting text search, date expressions, and logical operators"""
        if not query or query.strip() == "":
            return self

        q_object = parse_query(query)
        if q_object:
            return self.filter(q_object)
        return self

    def with_query_params(self, query_params: EventsSearchParams) -> Self:
        out = self
        if query_params.start_date and query_params.end_date:
            out = out.in_view(query_params.start_date, query_params.end_date)

        if query_params.min_duration:
            out = out.min_duration(query_params.min_duration)

        if query_params.search_query:
            out = out.search_query(query_params.search_query)

        return out


class SearchableManager(models.Manager["Event"]):
    def get_queryset(self) -> SearchableQuerySet:
        return SearchableQuerySet(self.model, using=self._db)


class Canvas(models.Model):
    name = models.CharField(max_length=200)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self) -> str:
        return f"Canvas({self.name})"

    def get_saved_searches_ordered(self) -> QuerySet[SavedSearch]:
        """Saved searches in this canvas's order (`CanvasSavedSearch.order`)"""
        return self.saved_searches.order_by("canvassavedsearch__order")


class CanvasSavedSearch(models.Model):
    """Intermediate model for many-to-many relationship between Canvas and SavedSearch with ordering"""

    canvas = models.ForeignKey(Canvas, on_delete=models.CASCADE)
    saved_search = models.ForeignKey("SavedSearch", on_delete=models.CASCADE)
    order = models.PositiveIntegerField()

    class Meta:
        unique_together = [("canvas", "saved_search")]
        ordering = ["order"]

    def __str__(self) -> str:
        return f"Canvas({self.canvas.name}) - SavedSearch({self.saved_search.name}) - Order({self.order})"


class SavedSearch(models.Model):
    name = models.CharField(max_length=200)
    canvases = models.ManyToManyField(Canvas, through=CanvasSavedSearch, related_name="saved_searches")
    query = models.JSONField()

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self) -> str:
        return f"SavedSearch({self.name})"


class Event(models.Model):
    EVENT_TYPE_CONTINUOUS = "continuous"
    EVENT_TYPE_INSTANT = "instant"

    EVENT_TYPE_CHOICES = [
        (EVENT_TYPE_CONTINUOUS, "Continuous"),
        (EVENT_TYPE_INSTANT, "Instant"),
    ]

    event_type = models.CharField(max_length=20, choices=EVENT_TYPE_CHOICES, default=EVENT_TYPE_CONTINUOUS)
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    start_timestamp_iso = models.TextField()
    end_timestamp_iso = models.TextField(blank=True)
    start_timestamp = models.BigIntegerField()
    end_timestamp = models.BigIntegerField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = models.Manager()
    search = SearchableManager()

    class Meta:
        ordering = ["start_timestamp"]
        permissions = [("open_herodotus", "Can open Herodotus")]

    def __str__(self) -> str:
        return f"{self.title} ({self.start_timestamp_iso})"

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.start_timestamp = HistoricalDateTime.from_iso(self.start_timestamp_iso).key
        self.end_timestamp = HistoricalDateTime.from_iso(self.end_timestamp_iso).key if self.end_timestamp_iso else None
        self.clean()
        super().save(*args, **kwargs)

    def clean(self) -> None:
        if not self.start_timestamp:
            raise ValidationError("Events require a start timestamp")
        # For instant events, end_timestamp should be None
        if self.event_type == self.EVENT_TYPE_INSTANT:
            if self.end_timestamp is not None:
                raise ValidationError("Instant events should not have an end timestamp")

        # For continuous events, end_timestamp is required
        elif self.event_type == self.EVENT_TYPE_CONTINUOUS:
            if not self.end_timestamp:
                raise ValidationError("Continuous events require an end timestamp")
            if self.start_timestamp > self.end_timestamp:
                raise ValidationError("Start timestamp must be before end timestamp")

        else:
            raise ValidationError(f"Unknown event type: {self.event_type}")


class EventCanvasOption(models.Model):
    """Intermediate model for many-to-many relationship between Canvas and Event with rendering options"""

    RENDERING_TYPE_EVENT = "event"
    RENDERING_TYPE_MARKER = "marker"

    RENDERING_TYPE_CHOICES = [
        (RENDERING_TYPE_EVENT, "Event"),
        (RENDERING_TYPE_MARKER, "Marker"),
    ]

    canvas = models.ForeignKey(Canvas, on_delete=models.CASCADE)
    event = models.ForeignKey(Event, on_delete=models.CASCADE)
    rendering_type = models.CharField(max_length=20, choices=RENDERING_TYPE_CHOICES)

    class Meta:
        unique_together = [("canvas", "event")]

    def __str__(self) -> str:
        return f"Canvas({self.canvas.name}) - Event({self.event.title}) - RenderingType({self.rendering_type})"
