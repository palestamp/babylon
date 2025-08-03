from rest_framework import serializers

from .models import Event


class EventSerializer(serializers.ModelSerializer):
    class Meta:
        model = Event
        fields = [
            "id",
            "title",
            "description",
            "start_timestamp",
            "end_timestamp",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["created_at", "updated_at"]

    def validate(self, data):
        """
        Check that start_timestamp is before end_timestamp.
        """
        if "start_timestamp" in data and "end_timestamp" in data:
            if data["start_timestamp"] > data["end_timestamp"]:
                raise serializers.ValidationError(
                    "Start timestamp must be before end timestamp"
                )
        return data

    def validate_title(self, value):
        """
        Check that title is not empty after stripping whitespace.
        """
        if not value.strip():
            raise serializers.ValidationError("Title cannot be empty")
        return value.strip()
