"""Labels: names for time that say where the chains assigned to them may go, and the times they cover."""

from datetime import timedelta

from django.db import transaction

from ...forms import LabelForm, LabelTimeForm
from ...models import Label, LabelTime
from ..local_time import wall
from ..scheduler import replan
from .occurrences import shift_changes


def save_label(form: LabelForm) -> Label:
    """Save a label. A new one may come with its first time."""
    with transaction.atomic():
        label: Label = form.save()
        first = form.first_time()
        if first is not None:
            first.save()
        replan()
    return label


def delete_label(label: Label) -> None:
    """Its times go with it, and its chains go back to the default label."""
    with transaction.atomic():
        label.delete()
        replan()


def save_label_time(form: LabelTimeForm) -> LabelTime:
    """Save a time of a label. Other hours or days hold for all of it, so earlier "this and following" changes go; the
    days you left out or moved stay as they are."""
    given: LabelTime = form.instance
    with transaction.atomic():
        before = LabelTime.objects.get(pk=given.pk) if given.pk is not None else None
        given = form.save()
        if before is not None and form.changes_hours:
            given.retimes.all().delete()
            old, new = wall(before.start), wall(given.start)
            if given.repeats:
                shift_changes(given, timedelta(hours=new.hour - old.hour, minutes=new.minute - old.minute))
            else:
                given.skips.all().delete()  # a move was from the old start
        replan()
    return given


def delete_label_time(given: LabelTime) -> None:
    with transaction.atomic():
        given.delete()
        replan()
