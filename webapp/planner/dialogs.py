"""What the week's one dialog shows about each block. The page carries this as data, and builds the dialog of the
block you open (`partials/week_dialog.html`). What a block doesn't have is left out, and the dialog shows it only
when it is there."""

from collections.abc import Collection
from datetime import date, datetime

from django.urls import reverse
from django.utils import timezone
from django.utils.formats import date_format

from .services.weekview import Block, LabelBlock, Week

Data = dict[str, object]


def _day(moment: datetime) -> str:
    return date_format(timezone.localtime(moment), "Y-m-d")


def _clock(moment: datetime) -> str:
    return date_format(timezone.localtime(moment), "H:i")


def _when(moment: datetime) -> str:
    return date_format(timezone.localtime(moment), "D j M, H:i")


def _url(name: str, pk: int) -> str:
    return reverse(f"planner:{name}", args=(pk,))


def _present(data: Data) -> Data:
    return {name: value for name, value in data.items() if value not in (None, False, "")}


def _move(kind: str, pk: int, start: datetime, end: datetime, key: datetime | None) -> Data:
    """The fields of "Move to…"."""
    return _present(
        {
            "kind": kind,
            "id": pk,
            "start": timezone.localtime(key).isoformat() if key is not None else "",
            "date": _day(start),
            "from": _clock(start),
            "to": _clock(end),
        }
    )


def _left(block: Block) -> Data | None:
    left, step = block.work_left, block.occurrence.step
    if left is None or step is None or step.amount is None:
        return None
    return {
        "amount": left.amount,
        "minutes": left.minutes,
        "unit": left.unit,
        "total": step.amount,
        "before": step.amount - left.amount,  # where you were: "now at" counts from the step's beginning
    }


def _finish(block: Block) -> Data:
    """ "Done" and "Partly done…", for the part you can finish now."""
    occurrence = block.occurrence
    pk = occurrence.part_pk
    assert pk is not None
    left = block.work_left
    data: Data = {"done": _url("part_done", pk)}
    if occurrence.minutes >= 10 or (left is not None and left.minutes >= 10):
        data |= _present(
            {
                "partly": _url("part_partly_done", pk),
                "minutes": occurrence.minutes,
                "start": timezone.localtime(occurrence.start).isoformat(),
                "left": _left(block),
            }
        )
    return data


def _item(block: Block, actionable: set[int], tomorrow: date, unsynced: Collection[int]) -> Data:
    occurrence = block.occurrence
    series, step = occurrence.series, occurrence.step
    editable = block.editable
    pinned = ""
    if occurrence.pinned:
        pinned = "moved in Google Calendar" if series.imported else "manually scheduled"
        if occurrence.moved_from and occurrence.moved_from != occurrence.start:
            pinned += f" from {_when(occurrence.moved_from)}"
    pinned_step = occurrence.pinned and editable
    late = ""
    if occurrence.late:
        late = f"late: {occurrence.why}" if occurrence.no_room else "after its deadline"
    meeting = occurrence.meeting
    data: Data = {
        "unsynced": occurrence.part_pk in unsynced,
        "label": f"{block.label if meeting is not None or occurrence.kept else series.title}, {_when(occurrence.start)}–{_clock(occurrence.end)}",
        "series": series.title,
        "series_url": _url("series_detail", series.pk),
        "why": occurrence.why if not block.overlapping and not occurrence.no_room else "",
        "imported": series.imported,
        "pinned": pinned,
        "late": late,
        "overlap": occurrence.why if block.overlapping else "",
        "editable": editable,
        "google_url": meeting.link if meeting is not None else series.google_url,
    }
    if meeting is not None and meeting.title:
        data["meeting"] = _present({"title": meeting.title, "location": meeting.location})
    if occurrence.kept:
        start = timezone.localtime(occurrence.start).isoformat()
        data |= {"imported": False, "kept": {"url": reverse("planner:kept_free_release"), "start": start}}
    if step is not None:
        data["step"] = _present(
            {"position": step.position, "title": step.title, "description": step.description}
            | ({"part": occurrence.part, "parts": occurrence.parts} if occurrence.parts > 1 else {})
        )
        if pinned_step and occurrence.part_pk is not None:
            data["unpin"] = _url("part_unpin", occurrence.part_pk)
        if block.waits and step.pinned_not_before is not None:
            data["wait"] = {"since": _when(step.pinned_not_before), "url": _url("step_move", step.pk)}
    elif pinned_step and occurrence.skip_pk is not None:
        data["restore"] = _url("occurrence_restore", occurrence.skip_pk)
    if not editable:
        return _present(data)
    if step is not None and occurrence.part_pk is not None:
        data["move"] = _move("part", occurrence.part_pk, occurrence.start, occurrence.end, None)
        if occurrence.part_pk in actionable:
            data["finish"] = _finish(block)
    elif step is None:
        move = _move("occurrence", series.pk, occurrence.start, occurrence.end, occurrence.key)
        data["move"] = move
        if series.kind == "recurring":
            move["scope"] = True
            data["skip"] = {"url": _url("occurrence_skip", series.pk), "start": move.get("start", "")}
    if step is not None and not occurrence.done:
        data["later"] = _present(
            {
                "url": _url("step_move", step.pk),
                "position": step.position,
                "tomorrow": tomorrow.isoformat() if _day(occurrence.start) < tomorrow.isoformat() else "",
            }
        )
    return _present(data)


def _label_item(block: LabelBlock, work_label: int | None) -> Data:
    occurrence = block.occurrence
    label, given = occurrence.label, occurrence.time
    editable = block.editable
    data: Data = {
        "label": f"time of {label.name}, {_when(occurrence.start)}–{_clock(occurrence.end)}",
        "name": label.name,
        "url": _url("label_edit", label.pk),
        "moved": f"moved from {_when(occurrence.moved_from)}" if occurrence.pinned and occurrence.moved_from else "",
        "editable": editable,
    }
    if editable:
        move = _move("label", given.pk, occurrence.start, occurrence.end, occurrence.key)
        data["move"] = move
        if occurrence.skip_pk is not None:
            data["restore"] = _url("label_skip_restore", occurrence.skip_pk)
        if given.repeats:
            move["scope"] = True
            data["work"] = label.pk == work_label
            data["skip"] = {"url": _url("label_time_skip", given.pk), "start": move.get("start", "")}
    return _present(data)


def week_dialogs(
    week: Week, actionable: set[int], tomorrow: date, work_label: int | None, unsynced: Collection[int] = ()
) -> dict[str, Data]:
    """By the id the page gives each block."""
    found: dict[str, Data] = {}
    for day in week.days:
        for label_time in day.label_times:
            found[label_time.id] = _label_item(label_time, work_label) | {"of": "label"}
        for block in [*day.early, *day.blocks]:
            found[block.id] = _item(block, actionable, tomorrow, unsynced) | {"of": "item"}
    return found
