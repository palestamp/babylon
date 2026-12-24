from typing import Self

from pydantic import BaseModel, ValidationInfo, field_validator, model_validator

from .datetime_ext import HistoricalDateTime


class EventsSearchParams(BaseModel):
    """
    Pydantic model for validating date range query parameters.

    Supports both YYYY-MM-DD and YYYY-MM-DD HH:MM formats.
    Automatically converts to timezone-aware datetime objects.
    """

    start_date: HistoricalDateTime | None = None
    end_date: HistoricalDateTime | None = None
    min_duration: int | None = None
    search_query: str | None = None
    canvas_id: int | None = None

    @field_validator("canvas_id", mode="before")
    @classmethod
    def must_be_integer(cls, v: str | None, info: ValidationInfo) -> int | None:
        if not v:
            return None

        if isinstance(v, int):
            return v

        try:
            return int(v)

        except ValueError, TypeError:
            field_name = info.field_name or "canvas_id"
            raise ValueError(f"Invalid {field_name} format. Expected integer") from None

    @field_validator("start_date", "end_date", mode="before")
    @classmethod
    def parse_date_param(cls, v: str | None, info: ValidationInfo) -> HistoricalDateTime | None:
        """
        Parse date parameter supporting both YYYY-MM-DD and YYYY-MM-DD HH:MM formats.
        Returns timezone-aware datetime object or None if parsing fails.
        """
        if not v:
            return None

        if isinstance(v, HistoricalDateTime):
            return v

        try:
            # Try parsing as datetime first (YYYY-MM-DD HH:MM)
            dt = HistoricalDateTime.from_iso(v)
            if dt:
                return dt

        except ValueError, TypeError:
            field_name = info.field_name or "date"
            raise ValueError(f"Invalid {field_name} format. Expected YYYY-MM-DD or YYYY-MM-DD HH:MM") from None

        field_name = info.field_name or "date"
        raise ValueError(f"Invalid {field_name} format. Expected YYYY-MM-DD or YYYY-MM-DD HH:MM")

    @model_validator(mode="after")
    def validate_date_range(self) -> Self:
        """
        Validate that start_date is before end_date if both are provided.
        """
        if self.start_date and self.end_date and self.start_date > self.end_date:
            raise ValueError("start_date must be before end_date")
        return self

    @model_validator(mode="after")
    def validate_search_type(self) -> Self:
        """
        Validate that only search_query or canvas_id is provided
        """

        if self.search_query and self.canvas_id:
            raise ValueError("search_query and canvas_id are mutually exclusive parameters")
        return self
