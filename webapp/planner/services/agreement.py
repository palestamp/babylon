"""Who changed what: one part of a project stands in two calendars, Babylon's plan and your work calendar, and either may
move it. Pure: no Django, nothing read.

Only what both sides last *agreed* on tells who moved something: the side that still says that didn't. One change at a
time is *sent*, and counts as under way until the calendar shows it, so that an answer that is late is never taken for a
change by hand. The rules:

* moved in the calendar: Babylon follows, unless you put the part somewhere by hand after that;
* moved in Babylon: the event is sent there;
* deleted in the calendar: the work goes elsewhere (`DELETED`);
* an event that has begun is left alone, unless you change it."""

from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from enum import Enum

type Span = tuple[datetime, datetime]

PATIENCE = timedelta(minutes=10)  # how long a change may be under way before it is sent once more


class Do(Enum):
    NOTHING = "nothing"  # both sides agree, or there is nothing to say
    WAIT = "wait"  # for a change that is under way, or for the laptop to say more
    SEND = "send"  # write `span` in the calendar
    FOLLOW = "follow"  # Babylon has to move the part to `span`
    REMOVE = "remove"  # delete the event
    DELETED = "deleted"  # you deleted the event: it was at `span`
    FORGET = "forget"  # there is no event any more, and none is wanted


@dataclass(frozen=True)
class Known:
    """What is known of an event."""

    agreed: Span | None = None
    sent: Span | None = None
    sent_at: datetime | None = None
    written: bool = False  # the laptop saved what was sent
    seen: Span | None = None  # where the calendar has it
    changed: datetime | None = None  # when it last changed there, if Google says so
    unsure: bool = False  # Google stopped listing it, and the laptop hasn't said whether it is there
    gone: bool = False  # neither Google nor the laptop has it
    removed_at: datetime | None = None  # the laptop deleted it, as asked

    @property
    def at(self) -> Span | None:
        return self.seen or self.agreed

    @property
    def moved_by_hand(self) -> bool:
        return self.seen is not None and self.seen not in (self.agreed, self.sent)


@dataclass(frozen=True)
class Wanted:
    """The part in Babylon's plan."""

    span: Span
    placed_at: datetime | None = None  # when you put it there by hand, if you did
    near: bool = True  # soon enough to get an event, when it has none
    new_text: bool = False  # it has another name or description than was sent


@dataclass(frozen=True)
class Answer:
    do: Do
    span: Span | None = None


def arrived(known: Known) -> Known:
    """Once the calendar shows what was sent, that is what both agree on. (When only the text was sent the calendar
    looks the same as before, so then the laptop has to have said that it wrote it.)"""
    if known.sent is not None and known.seen == known.sent and (known.written or known.sent != known.agreed):
        return replace(known, agreed=known.sent, sent=None, sent_at=None, written=False)
    return known


def decide(known: Known | None, wanted: Wanted | None, now: datetime) -> Answer:
    """What to do about one part (`wanted` None: it is finished, gone, or its project isn't synced)."""
    if known is None:
        known = Known()
    known = arrived(known)
    if known.removed_at is not None:
        if known.seen is None or known.gone:
            return Answer(Do.FORGET)
        return Answer(Do.WAIT if now - known.removed_at < PATIENCE else Do.REMOVE)
    at = known.at
    if known.gone:
        where = at or known.sent
        return Answer(Do.FORGET) if wanted is None or where is None or where[1] <= now else Answer(Do.DELETED, where)
    if known.unsure:
        return Answer(Do.WAIT)
    if wanted is not None and known.moved_by_hand:
        assert known.seen is not None
        newer_here = wanted.placed_at is not None and known.changed is not None and wanted.placed_at > known.changed
        if wanted.span == known.seen or not newer_here:
            return Answer(Do.FOLLOW, known.seen)
        return Answer(Do.SEND, wanted.span)
    if known.sent is not None:
        if known.sent_at is not None and now - known.sent_at < PATIENCE:
            return Answer(Do.WAIT)
        if wanted is not None:
            return Answer(Do.SEND, known.sent)  # the same again: an older one that is late still makes sense then
    if wanted is None:
        if at is None:
            return Answer(Do.FORGET if known.sent is None else Do.REMOVE)
        return Answer(Do.REMOVE if at[0] > now else Do.NOTHING)
    if at is None:
        return Answer(Do.SEND, wanted.span) if wanted.near and wanted.span[0] > now else Answer(Do.NOTHING)
    if at[0] <= now < at[1] or wanted.span[1] <= now or (wanted.span == at and not wanted.new_text):
        return Answer(Do.NOTHING)
    return Answer(Do.SEND, wanted.span)
