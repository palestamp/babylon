from datetime import datetime
from typing import Optional

from django.utils import timezone as django_timezone
from django.utils.dateparse import parse_datetime, parse_date
from pydantic import BaseModel, field_validator, ValidationInfo


class DateRangeQueryParams(BaseModel):
    """
    Pydantic model for validating date range query parameters.

    Supports both YYYY-MM-DD and YYYY-MM-DD HH:MM formats.
    Automatically converts to timezone-aware datetime objects.
    """

    start_date: Optional[datetime] = None
    end_date: Optional[datetime] = None

    @field_validator("start_date", "end_date", mode="before")
    @classmethod
    def parse_date_param(
        cls, v: Optional[str], info: ValidationInfo
    ) -> Optional[datetime]:
        """
        Parse date parameter supporting both YYYY-MM-DD and YYYY-MM-DD HH:MM formats.
        Returns timezone-aware datetime object or None if parsing fails.
        """
        if not v:
            return None

        if isinstance(v, datetime):
            return v

        try:
            # Try parsing as datetime first (YYYY-MM-DD HH:MM)
            dt = parse_datetime(v)
            if dt:
                return dt

            # Try parsing as date (YYYY-MM-DD)
            date_obj = parse_date(v)
            if date_obj:
                naive_dt = datetime.combine(date_obj, datetime.min.time())
                return django_timezone.make_aware(naive_dt)
        except (ValueError, TypeError) as e:
            field_name = info.field_name or "date"
            raise ValueError(
                f"Invalid {field_name} format. Expected YYYY-MM-DD or YYYY-MM-DD HH:MM"
            )

        field_name = info.field_name or "date"
        raise ValueError(
            f"Invalid {field_name} format. Expected YYYY-MM-DD or YYYY-MM-DD HH:MM"
        )

    def validate_date_range(self) -> None:
        """
        Validate that start_date is before end_date if both are provided.
        """
        if self.start_date and self.end_date and self.start_date > self.end_date:
            raise ValueError("start_date must be before end_date")
