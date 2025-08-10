from rest_framework import serializers

from .models import Event


class EventSerializer(serializers.ModelSerializer):
    class Meta:
        model = Event
        fields = [
            "id",
            "title",
            "description",
            "event_type",
            "start_timestamp",
            "end_timestamp",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["created_at", "updated_at"]

    def validate(self, attrs):
        """
        Validate event data based on event type.
        """
        event_type = attrs.get("event_type", Event.EVENT_TYPE_CONTINUOUS)
        start_timestamp = attrs.get("start_timestamp")
        end_timestamp = attrs.get("end_timestamp")

        # For instant events, end_timestamp should be None
        if event_type == Event.EVENT_TYPE_INSTANT:
            if end_timestamp is not None:
                raise serializers.ValidationError(
                    "Instant events should not have an end timestamp"
                )

        # For continuous and background events, validate timestamps
        elif event_type in [Event.EVENT_TYPE_CONTINUOUS, Event.EVENT_TYPE_BACKGROUND]:
            if end_timestamp is None:
                raise serializers.ValidationError(
                    "Continuous and background events require an end timestamp"
                )
            if start_timestamp and end_timestamp and start_timestamp > end_timestamp:
                raise serializers.ValidationError(
                    "Start timestamp must be before end timestamp"
                )

        return attrs

    def validate_title(self, value):
        """
        Check that title is not empty after stripping whitespace.
        """
        if not value.strip():
            raise serializers.ValidationError("Title cannot be empty")
        return value.strip()
