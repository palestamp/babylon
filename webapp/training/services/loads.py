"""What the number beside a set means (`models.Load`), said the same way wherever a weight shows, and what it adds up to.

`load` is always a `convention` (of an `Exercise` or a `SessionExercise`): empty for the entries from before it was
asked, whose weight may be a total or per hand, so it stays plain "kg"."""

from decimal import Decimal

from ..models import Load

FIELDS = {  # over the input, and what a screen reader adds to "Set 1 weight"
    "": ("kg", ""),
    Load.TOTAL: ("kg total", " total"),
    Load.PER_HAND: ("kg / hand", " per hand"),
    Load.ADDED: ("+ kg", " added"),
    Load.ASSISTANCE: ("kg assist", " of assistance"),
}


def kg(weight: Decimal | None) -> str:
    """A weight without trailing zeros: 80.00 → 80, 82.50 → 82.5; empty for none."""
    return "" if weight is None else f"{weight.normalize():f}"


def said(weight: Decimal | None, load: str) -> str:
    """ "80 kg total", "20 kg per hand", "+10 kg", "15 kg assistance", "BW" (just your body), "80 kg" when nobody said
    what it is; empty for a weighted exercise without a weight."""
    if load in (Load.ADDED, Load.ASSISTANCE) and not weight:
        return "BW"
    if weight is None:
        return ""
    if load == Load.ADDED:
        return f"+{kg(weight)} kg"
    after = {Load.TOTAL.value: " total", Load.PER_HAND.value: " per hand", Load.ASSISTANCE.value: " assistance"}
    return f"{kg(weight)} kg{after.get(load, '')}"


def performed(reps: int | None, weight: Decimal | None, load: str) -> str:
    """A set in words: "20 kg per hand × 8"."""
    lifted = said(weight, load)
    return f"{lifted} × {reps}" if lifted else f"{reps} reps"


def volume(reps: int, weight: Decimal | None, load: str) -> Decimal:
    """The kilos a set adds to the week's: both hands of a load per hand, and none for assistance, which is weight you
    didn't lift (your own body is never counted either)."""
    hands = {Load.PER_HAND.value: 2, Load.ASSISTANCE.value: 0}.get(load, 1)
    return (weight or Decimal(0)) * reps * hands


def heavier(weight: Decimal | None, load: str) -> Decimal:
    """For comparing sets of one convention: the harder one is larger, so less assistance is more."""
    return -(weight or Decimal(0)) if load == Load.ASSISTANCE else weight or Decimal(0)
