from typing import Any

from rest_framework import serializers

from .datetime_ext import HistoricalDateTime
from .models import Canvas, CanvasSavedSearch, Event, EventCanvasOption, SavedSearch


class EventSerializer(serializers.ModelSerializer[Event]):
    rendering_type = serializers.SerializerMethodField()

    class Meta:  # pyright: ignore[reportIncompatibleVariableOverride]
        model = Event
        fields = [
            "id",
            "title",
            "description",
            "event_type",
            "start_timestamp_iso",
            "end_timestamp_iso",
            "rendering_type",
        ]
        read_only_fields = ["created_at", "updated_at"]

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        """
        Validate event data based on event type.
        """
        event_type = attrs.get("event_type", Event.EVENT_TYPE_CONTINUOUS)
        start_timestamp = attrs.get("start_timestamp_iso")
        end_timestamp = attrs.get("end_timestamp_iso")

        start_timestamp = HistoricalDateTime.from_iso(start_timestamp) if start_timestamp else None
        end_timestamp = HistoricalDateTime.from_iso(end_timestamp) if end_timestamp else None

        # For instant events, end_timestamp should be None
        if event_type == Event.EVENT_TYPE_INSTANT:
            if end_timestamp is not None:
                raise serializers.ValidationError("Instant events should not have an end timestamp")

        # For continuous events, validate timestamps
        elif event_type == Event.EVENT_TYPE_CONTINUOUS:
            if end_timestamp is None:
                raise serializers.ValidationError("Continuous events require an end timestamp")
            if start_timestamp and end_timestamp and start_timestamp > end_timestamp:
                raise serializers.ValidationError("Start timestamp must be before end timestamp")

        return attrs

    def validate_title(self, value: str) -> str:
        """
        Check that title is not empty after stripping whitespace.
        """
        if not value.strip():
            raise serializers.ValidationError("Title cannot be empty")
        return value.strip()

    def get_rendering_type(self, obj: Event) -> str:
        """
        Get the rendering type for this event on the current canvas.
        Uses the annotated rendering_type field if available, otherwise defaults to 'event'.
        """
        # If the queryset was annotated with rendering_type, use it
        if hasattr(obj, "rendering_type"):
            return str(obj.rendering_type)

        # Fallback to default if no annotation
        return EventCanvasOption.RENDERING_TYPE_EVENT


class SavedSearchSerializer(serializers.ModelSerializer[SavedSearch]):
    canvases = serializers.PrimaryKeyRelatedField(many=True, queryset=Canvas.objects.all())

    class Meta:  # pyright: ignore[reportIncompatibleVariableOverride]
        model = SavedSearch
        fields = [
            "id",
            "name",
            "canvases",
            "query",
        ]

    def validate_name(self, value: str) -> str:
        """
        Check that name is not empty after stripping whitespace.
        """
        if not value.strip():
            raise serializers.ValidationError("Name cannot be empty")
        return value.strip()

    def create(self, validated_data: dict[str, Any]) -> SavedSearch:
        """Create SavedSearch and handle M2M relationship with order"""
        canvases_data = validated_data.pop("canvases")
        saved_search = SavedSearch.objects.create(**validated_data)

        # Create M2M relationships through intermediate table with order

        for order, canvas in enumerate(canvases_data, 1):
            CanvasSavedSearch.objects.create(canvas=canvas, saved_search=saved_search, order=order)

        return saved_search

    def update(self, instance: SavedSearch, validated_data: dict[str, Any]) -> SavedSearch:
        """Update SavedSearch and handle M2M relationship changes"""
        canvases_data = validated_data.pop("canvases", None)

        # Update basic fields
        for attr, value in validated_data.items():
            setattr(instance, attr, value)
        instance.save()

        if canvases_data is not None:
            # Clear existing relationships and create new ones

            CanvasSavedSearch.objects.filter(saved_search=instance).delete()

            for order, canvas in enumerate(canvases_data, 1):
                CanvasSavedSearch.objects.create(canvas=canvas, saved_search=instance, order=order)

        return instance


class CanvasSerializer(serializers.ModelSerializer[Canvas]):
    saved_searches = serializers.SerializerMethodField()

    class Meta:  # pyright: ignore[reportIncompatibleVariableOverride]
        model = Canvas
        fields = [
            "id",
            "name",
            "saved_searches",
        ]

    def get_saved_searches(self, obj: Canvas) -> Any:
        """In this canvas's order (`CanvasSavedSearch.Meta`); the links, so that a prefetch is used"""
        saved_searches = [link.saved_search for link in obj.canvassavedsearch_set.all()]
        return SavedSearchSerializer(saved_searches, many=True).data

    def validate_name(self, value: str) -> str:
        """
        Check that name is not empty after stripping whitespace.
        """
        if not value.strip():
            raise serializers.ValidationError("Name cannot be empty")
        return value.strip()
