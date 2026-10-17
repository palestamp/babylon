"""Single definition of "purchased", "owned" and "sold" for book filters.

purchased: bought at some point (sold books included) - the basis for history.
owned:     purchased and not sold - what is physically on the shelf now.
sold:      has a sale date.

Pass `prefix` (e.g. "book__") to filter through a relation.
"""

from django.db.models import Q


def purchased_q(prefix: str = "") -> Q:
    return Q(**{f"{prefix}purchase_date__isnull": False})


def owned_q(prefix: str = "") -> Q:
    return purchased_q(prefix) & Q(**{f"{prefix}sale_date__isnull": True})


def sold_q(prefix: str = "") -> Q:
    return Q(**{f"{prefix}sale_date__isnull": False})
