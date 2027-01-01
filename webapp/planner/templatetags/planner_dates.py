from datetime import datetime

from django import template
from django.utils import timezone

from ..services.windows import day_said

register = template.Library()


@register.filter
def day_parts(moment: datetime) -> list[str]:
    """ "Sat", "2" and "Jan" ("Jan 2028" in another year than now), for a column each."""
    return day_said(timezone.localdate(moment)).split(" ", 2)
