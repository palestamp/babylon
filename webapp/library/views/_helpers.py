import logging
from datetime import date

from django.http import HttpRequest, HttpResponse
from django_htmx.middleware import HtmxDetails

logger = logging.getLogger(__name__)


class HtmxHttpRequest(HttpRequest):
    htmx: HtmxDetails


def positive_int(raw: str | None) -> int | None:
    """`raw` as an integer above zero, else None (blank, non-numeric, zero)."""
    value = (raw or "").strip()
    return int(value) if value.isdigit() and int(value) > 0 else None


def error_response(message: str, status: int = 400) -> HttpResponse:
    return HttpResponse(message, status=status)


def parse_iso_date(raw: str | None) -> date | None:
    """`raw` as a date, None when blank; raises ValueError for anything else."""
    value = (raw or "").strip()
    return date.fromisoformat(value) if value else None
