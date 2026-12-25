"""Labels: names for time that say where the chains assigned to them may go."""

from django.db import transaction

from ...forms import LabelForm
from ...models import Label, Series
from ..scheduler import replan


def save_label(form: LabelForm) -> Label:
    """Save a label. A new one may come with its first time; times named after the label are renamed with it."""
    called = form.initial.get("name")
    with transaction.atomic():
        label: Label = form.save()
        if called and called != label.name:
            label.series.exclude(kind=Series.Kind.CHAIN).filter(title=called).update(title=label.name)
        first = form.first_time()
        if first is not None:
            first.label = label
            first.save()
        replan()
    return label


def delete_label(label: Label) -> None:
    """Its chains go back to the default label. Its times go too: without the label they would be events, in the way."""
    with transaction.atomic():
        label.series.exclude(kind=Series.Kind.CHAIN).delete()
        label.delete()
        replan()
