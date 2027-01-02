"""What the week's one dialog shows about each block. The page carries this as data, and builds the dialog of the
block you open (`partials/week_dialog.html`). What a block doesn't have is left out, and the dialog shows it only
when it is there."""

from datetime import datetime, time

from django.utils import timezone
from django.utils.formats import date_format

from .models import Series
from .services.scheduler import LabelHours, LabelOccurrence, Occurrence
from .services.weekview import Block, Week
from .services.windows import hours_said, on_day, span_said
from .solver import quoted
from .step_panel import Data, Panels, present, url


def _day(moment: datetime) -> str:
    return date_format(timezone.localtime(moment), "Y-m-d")


def _clock(moment: datetime) -> str:
    return date_format(timezone.localtime(moment), "H:i")


def _move(kind: str, pk: int, start: datetime, end: datetime, key: datetime | None) -> Data:
    """The fields of "Move"."""
    return present(
        {
            "kind": kind,
            "id": pk,
            "start": timezone.localtime(key).isoformat() if key is not None else "",
            "date": _day(start),
            "from": _clock(start),
            "to": _clock(end),
        }
    )


def owner(occurrence: Occurrence) -> tuple[str, int]:
    """What `planner:place` is told an occurrence of an event is of: a `kind` and an `id`."""
    if occurrence.time is not None:
        return "time", occurrence.time.pk
    return "occurrence", occurrence.series.pk


def time_url(occurrence: Occurrence) -> str:
    """Opens the time an occurrence of an event is of, in Edit event (`partials/event_time.html`)."""
    return f"{url('series_edit', occurrence.series.pk)}#time-{occurrence.time.pk if occurrence.time else 'first'}"


def skip_url(occurrence: Occurrence) -> str:
    kind, pk = owner(occurrence)
    return url("event_time_skip" if kind == "time" else "occurrence_skip", pk)


def restore_url(occurrence: Occurrence) -> str:
    """Takes back what you changed of it ("" when that is nothing)."""
    if occurrence.skip_pk is None:
        return ""
    return url("occurrence_restore" if occurrence.time is None else "event_time_restore", occurrence.skip_pk)


def _part(block: Block, panels: Panels) -> Data:
    """The step of a block: what its project's page shows of it too (`step_panel.py`), and about this part of it."""
    occurrence = block.occurrence
    step, pk = occurrence.step, occurrence.part_pk
    assert step is not None
    data = panels.about(step) | {"planned": panels.planned(step, occurrence, pk, block.editable)}
    if occurrence.parts > 1:
        data |= {"part": occurrence.part, "parts": occurrence.parts}
    if occurrence.done or pk is None or not block.editable:
        return data
    if pk == panels.next_parts.get(step.series_id):
        data["finish"] = panels.finish(step)
    else:
        stored = next((part for part in panels.parts[step.pk] if part.pk == pk), None)
        data["blocked"] = panels.blocked(step, stored) if stored is not None else ""
    return present(data)


def _both_stay(block: Block, panels: Panels) -> str:
    """Under an event of yours that repeats, as it does: what you can do with either."""
    mine = {s.title for s in panels.series.values() if s.kind == Series.Kind.RECURRING and not s.imported}
    others = {title for _, _, title in block.occurrence.overlaps}
    if not (block.editable and block.occurrence.series.title in mine and others <= mine):
        return ""
    if len(others) > 1:
        return "All events will remain scheduled. You can move, shorten or skip any of them."
    return "Both events will remain scheduled. You can move, shorten or skip either event."


def _item(block: Block, panels: Panels) -> Data:
    occurrence = block.occurrence
    series, step = occurrence.series, occurrence.step
    editable = block.editable
    data: Data = {
        "label": f"{series.title}, {span_said(occurrence.start, occurrence.end)}",
        "series": series.title,
        "series_url": url("series_detail", series.pk),
        "why": occurrence.why if not block.overlapping and not occurrence.no_room else "",
        "imported": series.imported,
        "overlap": f"Overlaps with {quoted(dict.fromkeys(title for _, _, title in occurrence.overlaps))}."
        if block.overlapping
        else "",
        "both": _both_stay(block, panels) if block.overlapping else "",
        "editable": editable,
        "google_url": series.google_url,
    }
    if step is not None:
        return present(data | {"step": _part(block, panels)})
    data["when"] = span_said(occurrence.start, occurrence.end)
    if occurrence.pinned:
        pinned = "Moved in Google Calendar" if series.imported else "Moved"
        if occurrence.moved_from and occurrence.moved_from != occurrence.start:
            pinned += f" · Originally scheduled for {on_day(occurrence.moved_from)}."
        data |= {"pinned": pinned, "why": ""}  # (it only says that again)
        if editable and occurrence.skip_pk is not None:
            data["restore"] = restore_url(occurrence)
    if not series.imported:
        data |= {"edit_time": time_url(occurrence), "edit": url("series_edit", series.pk)}
    if editable:
        move = _move(*owner(occurrence), occurrence.start, occurrence.end, occurrence.key)
        data["move"] = move
        if series.kind == "recurring":
            move |= {"scope": True, "several": occurrence.several}
            data["skip"] = {"url": skip_url(occurrence), "start": move.get("start", "")}
    return present(data)


def _label_head(lies: LabelHours | LabelOccurrence) -> Data:
    label, when = lies.label, span_said(lies.start, lies.end)
    return {
        "of": "label",
        "when": when,
        "label": f"{label.name} hours, {when}",
        "name": label.name,
        "url": url("label_edit", label.pk),
        "edit": url("label_edit", label.pk),
    }


def _label_item(occurrence: LabelOccurrence, editable: bool, last_work_hours: bool) -> Data:
    given = occurrence.time
    data = _label_head(occurrence) | {
        "moved": f"Originally scheduled for {on_day(occurrence.moved_from)}."
        if occurrence.pinned and occurrence.moved_from
        else "",
        "editable": editable,
    }
    if editable:
        move = _move("label", given.pk, occurrence.start, occurrence.end, occurrence.key)
        data["move"] = move
        if occurrence.skip_pk is not None:
            data["restore"] = url("label_skip_restore", occurrence.skip_pk)
        if given.repeats:
            move["scope"] = True
            data["work"] = last_work_hours
            data["skip"] = {"url": url("label_time_skip", given.pk), "start": move.get("start", "")}
    return present(data)


def week_dialogs(week: Week, panels: Panels, work_label: int | None) -> dict[str, Data]:
    """By the id the page gives each block."""
    found: dict[str, Data] = {}
    now = timezone.now()
    for day in week.days:
        midnight = timezone.make_aware(datetime.combine(day.date, time()))
        here = [lies for block in day.label_hours for lies in block.hours.times if lies.end > midnight]
        work = [lies for lies in here if lies.label.pk == work_label and timezone.localdate(lies.start) <= day.date]
        for stretch in day.label_hours:
            times = stretch.hours.times
            items = [_label_item(lies, lies.end > now, work == [lies]) for lies in times]
            if len(items) == 1:
                found[stretch.id] = items[0]
                continue
            # several that overlap: it asks which one you mean, and each has a dialog of its own
            ids = [f"{stretch.id}t{n}" for n in range(1, len(items) + 1)]
            found |= {pk: item | {"within": stretch.id} for pk, item in zip(ids, items, strict=True)}
            found[stretch.id] = _label_head(stretch.hours) | {
                "times": [
                    {"id": pk, "when": hours_said(lies.start, lies.end), "moved": lies.pinned}
                    for pk, lies in zip(ids, times, strict=True)
                ]
            }
        for block in [*day.early, *day.blocks]:
            found[block.id] = _item(block, panels) | {"of": "item"}
    return found
