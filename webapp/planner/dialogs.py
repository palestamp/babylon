"""What the week's one dialog shows about each block. The page carries this as data, and builds the dialog of the
block you open (`partials/week_dialog.html`). What a block doesn't have is left out, and the dialog shows it only
when it is there."""

from datetime import datetime

from django.utils import timezone
from django.utils.formats import date_format

from .models import Series
from .services.weekview import Block, LabelBlock, Week
from .services.windows import on_day, span_said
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
            data["restore"] = url("occurrence_restore", occurrence.skip_pk)
    if not series.imported:
        data["edit"] = url("series_edit", series.pk)
    if editable:
        move = _move("occurrence", series.pk, occurrence.start, occurrence.end, occurrence.key)
        data["move"] = move
        if series.kind == "recurring":
            move["scope"] = True
            data["skip"] = {"url": url("occurrence_skip", series.pk), "start": move.get("start", "")}
    return present(data)


def _label_item(block: LabelBlock, last_work_hours: bool) -> Data:
    occurrence = block.occurrence
    label, given = occurrence.label, occurrence.time
    editable = block.editable
    data: Data = {
        "when": span_said(occurrence.start, occurrence.end),
        "label": f"{label.name} hours, {span_said(occurrence.start, occurrence.end)}",
        "name": label.name,
        "url": url("label_edit", label.pk),
        "edit": url("label_edit", label.pk),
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
    for day in week.days:
        work = [hours for hours in day.label_times if hours.occurrence.label.pk == work_label]
        for label_time in day.label_times:
            last_work_hours = len(work) == 1 and label_time is work[0]
            found[label_time.id] = _label_item(label_time, last_work_hours) | {"of": "label"}
        for block in [*day.early, *day.blocks]:
            found[block.id] = _item(block, panels) | {"of": "item"}
    return found
