from datetime import timedelta
from decimal import Decimal

from django import template

register = template.Library()


@register.filter
def kg(weight: Decimal | None) -> str:
    """A weight without trailing zeros: 80.00 → 80, 82.50 → 82.5; empty for none."""
    if weight is None:
        return ""
    return f"{weight.normalize():f}"


@register.filter
def minutes(span: timedelta | None) -> str:
    """A duration as "1 h 05 min" or "45 min"."""
    if span is None:
        return ""
    total = int(span.total_seconds() // 60)
    hours, rest = divmod(total, 60)
    return f"{hours} h {rest:02d} min" if hours else f"{rest} min"
