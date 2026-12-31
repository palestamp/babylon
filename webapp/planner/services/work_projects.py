"""Projects in your work calendar, both ways. A chain with `on_work_calendar` has an event there for each part planned in
the next two weeks: named like the project, with the step in its description.

The events are read from Google with the meetings (`work_sync.py` hands them to `note`), so what you change there is
followed within minutes, also with your work laptop closed. Only the laptop can write (`laptop.py`), or tell an event that
you deleted from one that you marked as free: Google lists neither. What to do about a part is decided by `agreement.py`,
from its `WorkBlock` and the plan."""

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta
from typing import Any, Literal

from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from pydantic import BaseModel, Field

from ..google.client import Meeting
from ..models import BusyTime, KeptFree, Series, StepPart, WorkBlock
from ..solver import in_minutes
from . import agreement, history
from .agreement import Answer, Do, Known, Span, Wanted
from .editing import PlannerError, place_part
from .local_time import floor_minute, local_clock
from .scheduler import Snapshot, load, replan

AHEAD = timedelta(days=15)  # from the start of today: work until then gets an event
RUN = timedelta(minutes=1)  # longer than the laptop takes for one
REFRESH = "Apple Calendar on your work laptop is behind. If it stays so, open it and press Cmd+R."
PROBLEMS = {
    "stale": REFRESH,
    "gone": REFRESH,
    "repeats": "You made it repeat, so Babylon leaves it alone.",
    "foreign": "The app on your laptop didn't make this event (it was set up anew), and you renamed it: delete the event.",
}


class Done(BaseModel):
    """What came of one thing the laptop was asked."""

    part: int = 0
    uid: str = Field(default="", max_length=1024)
    said: Literal["done", "removed", "there", "gone", "stale", "repeats", "foreign", "failed"]
    start: int | None = None  # where the event is (of "there"), in seconds since 1970
    end: int | None = None
    why: str = ""


def _span(start: datetime | None, end: datetime | None) -> Span | None:
    return (start, end) if start is not None and end is not None else None


def _known(block: WorkBlock) -> Known:
    in_calendar = block.listed or block.vouched
    return Known(
        agreed=_span(block.agreed_start, block.agreed_end),
        sent=_span(block.sent_start, block.sent_end),
        sent_at=block.sent_at,
        written=block.written,
        seen=_span(block.seen_start, block.seen_end) if in_calendar else None,
        changed=block.changed_at if block.listed else None,
        unsure=block.missing_since is not None and not in_calendar and not block.absent,
        gone=block.absent and not block.listed,
        removed_at=block.removed_at,
    )


def _agree(block: WorkBlock, span: Span | None) -> None:
    block.agreed_start, block.agreed_end = span or (None, None)


def _send(block: WorkBlock, span: Span | None, now: datetime | None) -> None:
    """`span` is under way from `now` on (None: nothing is)."""
    block.sent_start, block.sent_end = span or (None, None)
    block.sent_at, block.written = now, False


# --- what the plan wants


@dataclass(frozen=True)
class _Part:
    part: StepPart
    title: str
    notes: str


def _parts(snapshot: Snapshot) -> dict[int, _Part]:
    """The unfinished parts of the projects that are synced, by their number."""
    names = {s.pk: s.title for s in snapshot.series if s.kind == Series.Kind.CHAIN and s.on_work_calendar}
    steps = {step.pk: step for step in snapshot.steps if step.series_id in names and step.done_at is None}
    found = {}
    for part in snapshot.parts:
        step = steps.get(part.step_id)
        if step is not None and part.done_at is None and not part.no_room:
            notes = f"{step.title}\n\n{step.description}".strip()
            found[part.pk] = _Part(part, names[step.series_id], notes.replace("\r\n", "\n"))
    return found


def _wanted(part: _Part, block: WorkBlock | None, now: datetime) -> Wanted:
    until = datetime.combine(timezone.localdate(now), time.min, timezone.get_current_timezone()) + AHEAD
    return Wanted(
        span=(part.part.start, part.part.end),
        placed_at=part.part.pinned_at if part.part.pinned else None,
        near=part.part.start < until,
        new_text=block is not None and (block.title, block.notes) != (part.title, part.notes),
    )


@dataclass
class _Case:
    """One part, with what is known of its event, and what to do."""

    part_id: int
    part: _Part | None
    block: WorkBlock | None
    answer: Answer


def _cases(snapshot: Snapshot, now: datetime) -> list[_Case]:
    parts = _parts(snapshot)
    blocks = {block.part_id: block for block in WorkBlock.objects.all()}
    found = []
    for part_id in sorted(parts.keys() | blocks.keys()):
        part, block = parts.get(part_id), blocks.get(part_id)
        wanted = _wanted(part, block, now) if part is not None else None
        answer = agreement.decide(_known(block) if block is not None else None, wanted, now)
        found.append(_Case(part_id, part, block, answer))
    return found


# --- what Google lists


def note(found: Iterable[Meeting], begin: datetime, now: datetime) -> list[Meeting]:
    """Keep where our events are, and return the others: the meetings. Call it with all that Google lists from `begin` on,
    inside the transaction that stores them."""
    blocks = list(WorkBlock.objects.all())
    meetings = list(found)
    if not blocks:
        return meetings
    by_uid: dict[str, list[Meeting]] = {}
    for meeting in meetings:
        by_uid.setdefault(meeting.uid, []).append(meeting)
    ours: set[str] = set()
    being_made = set()
    for block in blocks:
        known = _known(block)
        expected = known.sent or known.agreed or _span(block.seen_start, block.seen_end)
        if not block.uid:
            being_made.add(known.sent)
            continue
        # one that you made repeat is ours once; the others take their time like any meeting
        same = sorted(by_uid.get(block.uid, []), key=lambda m: abs(m.start - (expected[0] if expected else m.start)))
        if same:
            ours.add(same[0].id)
            block.seen_start, block.seen_end, block.changed_at = same[0].start, same[0].end, same[0].changed
            block.listed, block.missing_since, block.vouched, block.absent = True, None, False, False
        elif expected is not None and expected[1] > begin and block.listed:
            block.listed, block.missing_since = False, now
        settled = agreement.arrived(_known(block))
        if settled.agreed != known.agreed or settled.sent != known.sent:
            _agree(block, settled.agreed)
            _send(block, settled.sent, settled.sent_at)
            block.problem = ""
        block.save()
    # made on the laptop a moment ago, which hasn't told its id yet: no meeting
    stored = set(BusyTime.objects.values_list("google_id", flat=True)) if being_made else set()
    return [m for m in meetings if m.id not in ours and (m.id in stored or (m.start, m.end) not in being_made)]


# --- what you changed in the calendar


def _follow(case: _Case, span: Span) -> None:
    """Move the part to where its event is. If that can't be, the event goes back and you are told why."""
    assert case.part is not None and case.block is not None
    block = case.block
    part = StepPart.objects.filter(pk=case.part_id).first()  # (following another one may have moved it, or cut it anew)
    if part is None:
        return
    if (part.start, part.end) != span:
        try:
            place_part(part, span[0], in_minutes(span[1] - span[0]))
        except PlannerError as error:
            block.refused = f"{case.part.title} can't be at {local_clock(span[0])}. {error}"[:500]
    _agree(block, span)
    _send(block, None, None)
    block.save()


def _give_up(case: _Case, span: Span, now: datetime) -> None:
    """Its event was deleted: the time stays free and the work goes elsewhere."""
    assert case.block is not None
    KeptFree.objects.create(start=max(span[0], floor_minute(now)), end=span[1])
    StepPart.objects.filter(pk=case.part_id).update(pinned=False, pinned_at=None)
    case.block.delete()
    replan(now)


def follow(now: datetime | None = None) -> None:
    """Do in the plan what you did in the calendar, as one change that you can undo."""
    now = now or timezone.now()
    if not WorkBlock.objects.exists():
        return
    with transaction.atomic():
        cases = _cases(load(), now)
        for case in cases:
            if case.block is not None and case.answer.do is Do.FORGET:
                case.block.delete()
        if not any(case.answer.do in (Do.FOLLOW, Do.DELETED) for case in cases):
            return
        with history.recorded("followed your work calendar"):
            for case in cases:
                span = case.answer.span
                if case.answer.do is Do.FOLLOW and span is not None:
                    _follow(case, span)
                elif case.answer.do is Do.DELETED and span is not None:
                    _give_up(case, span, now)


# --- what the laptop is asked, and what it says


def heard(results: Iterable[Done], synced: datetime | None, now: datetime) -> None:
    """Keep what the laptop says. `synced`: how old its copy of the calendar is."""
    blocks = list(WorkBlock.objects.all())
    by_part = {block.part_id: block for block in blocks}
    by_uid = {block.uid: block for block in blocks if block.uid}
    for result in results:
        block = by_uid.get(result.uid) if result.uid else None
        block = block or by_part.get(result.part)
        if block is None or (block.uid and result.uid and block.uid != result.uid):
            continue
        if result.said == "done":
            block.uid = block.uid or result.uid
            block.written, block.absent, block.problem = block.sent_at is not None, False, ""
        elif result.said == "removed":
            block.removed_at, block.problem = now, ""
        elif result.said == "there":
            _there(block, result, synced, now)
        else:
            block.absent = result.said == "gone"
            block.problem = "" if block.absent and not block.listed else PROBLEMS.get(result.said, result.why)[:500]
            if not (block.absent and block.agreed_start is None):  # (else what was sent says where it was)
                _send(block, None, None)
                block.notes = ""  # not written, so to be sent again
        block.save()


def _there(block: WorkBlock, result: Done, synced: datetime | None, now: datetime) -> None:
    """The laptop has an event that Google doesn't list: marked as free, unless the laptop's copy is older than that."""
    since = block.missing_since or block.sent_at
    if block.listed or since is None or result.start is None or result.end is None:
        return
    block.absent = False
    if synced > since if synced is not None else now - since > agreement.PATIENCE:
        zone = timezone.get_current_timezone()
        block.seen_start = datetime.fromtimestamp(result.start, zone)
        block.seen_end = datetime.fromtimestamp(result.end, zone)
        block.vouched, block.problem = True, ""
        settled = agreement.arrived(_known(block))
        _agree(block, settled.agreed)
        if settled.sent is None:
            _send(block, None, None)
    elif block.missing_since is not None:
        block.vouched, block.problem = False, REFRESH


type Command = dict[str, Any]


def _seconds(span: Span) -> Command:
    return {"start": int(span[0].timestamp()), "end": int(span[1].timestamp())}


def any_synced() -> bool:
    return Series.objects.filter(on_work_calendar=True).exists() or WorkBlock.objects.exists()


def unheard(now: datetime) -> None:
    """The laptop starts another run and has nothing to say of what it was asked in one that must be over: the answer or its
    results got lost, so it is asked again. (An event it did make is found by its name and time.)"""
    lost = WorkBlock.objects.filter(written=False, sent_at__lt=now - RUN, sent_at__gt=now - agreement.PATIENCE)
    lost.update(sent_at=now - agreement.PATIENCE)


def needs_refresh() -> bool:
    """Is anything waiting for the laptop's copy of the calendar to be as new as Google?"""
    unsure = Q(missing_since__isnull=False, listed=False, vouched=False, removed_at=None)
    return WorkBlock.objects.filter(Q(problem=REFRESH) | unsure).exists()


def needs_google(now: datetime) -> bool:
    """Does it matter what Google says right now? When there is something to write, and when the laptop has written
    something that Google hasn't been seen to have."""
    return any(
        case.answer.do in (Do.SEND, Do.REMOVE)
        or (case.answer.do is Do.WAIT and case.block is not None and (case.block.written or case.block.removed_at))
        for case in _cases(load(), now)
    )


def commands(now: datetime, results: Iterable[Done] = ()) -> dict[str, list[Any]]:
    """What the laptop has to do now: events to `put` and `remove`, and ids to `ask` about. Not again what it just said in
    `results`: what it couldn't do is for its next run."""
    results = list(results)
    answered = {result.uid for result in results}
    failed = {result.part for result in results if result.said not in ("done", "removed", "there")}
    found: dict[str, list[Any]] = {"put": [], "remove": [], "ask": []}
    with transaction.atomic():
        for case in _cases(load(), now):
            if case.part_id in failed:
                continue
            block, span = case.block, case.answer.span
            known = _known(block) if block is not None else Known()
            was: Command = {"title": block.title if block is not None else ""}
            if known.at is not None:
                was |= _seconds(known.at)
            if case.answer.do is Do.SEND and case.part is not None and span is not None:
                block = block or WorkBlock(part_id=case.part_id)
                put = {"part": case.part_id, "uid": block.uid, "title": case.part.title, "notes": case.part.notes}
                found["put"].append(put | _seconds(span) | {"was": was})
                if known.moved_by_hand:
                    _agree(block, known.seen)  # seen, and overruled
                block.title, block.notes = case.part.title, case.part.notes
                _send(block, span, now)
                block.save()
            elif case.answer.do is Do.REMOVE and block is not None:
                if known.at is None and known.sent is not None:
                    was |= _seconds(known.sent)
                found["remove"].append({"part": case.part_id, "uid": block.uid, "was": was})
        begun = now - timedelta(days=1)
        unlisted = WorkBlock.objects.exclude(uid="").filter(listed=False, removed_at=None).exclude(agreed_end__lt=begun)
        found["ask"] = [uid for uid in unlisted.values_list("uid", flat=True) if uid not in answered]
    return found


# --- what the week says


@dataclass(frozen=True)
class Refusal:
    pk: int
    text: str


@dataclass(frozen=True)
class Status:
    """What isn't the same in both calendars."""

    parts: frozenset[int] = frozenset()  # that differ, or are under way
    count: int = 0  # those, and events that have to go
    problems: tuple[str, ...] = ()
    refusals: tuple[Refusal, ...] = field(default=())


def status(snapshot: Snapshot, now: datetime) -> Status:
    if snapshot.work is None:
        return Status()
    cases = _cases(snapshot, now)
    behind = [case for case in cases if case.answer.do not in (Do.NOTHING, Do.FORGET)]
    blocks = [case.block for case in cases if case.block is not None]
    return Status(
        parts=frozenset(case.part_id for case in behind if case.part is not None),
        count=len(behind),
        problems=tuple(
            sorted({case.block.problem for case in behind if case.block is not None and case.block.problem})
        ),
        refusals=tuple(Refusal(block.pk, block.refused) for block in blocks if block.refused),
    )
