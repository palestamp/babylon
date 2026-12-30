"""What the reviews add up to: a person's statistics in one dictionary, over the words they keep (forgetting a word
drops its answers, and a word the import dropped is not counted, as in the review itself). A paused
word's answers count, as they happened; what is known now and what comes up is of the words in review.

An answer counts once a day: only a day's first says whether a word was remembered, the later ones are the same word
relearnt. The first review of a word tests the day it was saved, before the schedule knows anything of it, so it is
kept apart from the recall the schedule aims at (`memory.RETENTION`)."""

from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, timedelta

from django.contrib.auth.models import User
from django.utils import timezone

from ..dictionaries import Dictionary
from ..models import Review, SavedWord
from . import memory
from .review import queue
from .search import Found, with_glosses

DAYS = 14  # a chart's length: as many bars as a phone has room for with their numbers
RECENT = 30  # days the recall tile looks back
HARD = 10  # words listed as forgotten most
GAPS = (  # days since the last review, up to and including
    (7, "within a week"),
    (30, "after 8 to 30 days"),
    (90, "after 1 to 3 months"),
    (None, "after longer"),
)
STRENGTHS = (  # a word's interval in days, up to and including
    (7, "up to a week"),
    (30, "8 to 30 days"),
    (90, "1 to 3 months"),
    (None, "longer"),
)


@dataclass(frozen=True)
class Answer:
    """A day's first answer about a word."""

    word_id: int
    day: date
    gap: int | None  # days since the word was last reviewed; None at its first review
    knew: bool


@dataclass(frozen=True)
class Bar:
    """A day of a chart; the heights are percents of the plot."""

    day: date
    count: int
    forgotten: int
    height: int
    forgotten_height: int


@dataclass(frozen=True)
class Share:
    """A row of a table: `count` out of `total`."""

    label: str
    count: int
    total: int

    @property
    def percent(self) -> int:
        return round(100 * self.count / self.total) if self.total else 0


@dataclass(frozen=True)
class Hard:
    found: Found
    times: int  # days on which it was forgotten


@dataclass(frozen=True)
class Stats:
    saved: int
    paused: int  # of them
    due: int  # today, for the header
    remembered: int  # words likely known if asked now
    reviewed: int  # words reviewed at least once
    recall: Share  # over the last `RECENT` days
    past: list[Bar]
    coming: list[Bar]
    gaps: list[Share]
    strengths: list[Share]
    hard: list[Hard]

    @property
    def active(self) -> int:
        """The words in review."""
        return self.saved - self.paused


def daily(rows: Iterable[tuple[int, date, bool]]) -> list[Answer]:
    """The first answer a day of each word, from (word, day, knew) in the order they were given."""
    last: dict[int, date] = {}
    answers = []
    for word_id, day, knew in rows:
        before = last.get(word_id)
        if before != day:
            answers.append(Answer(word_id, day, (day - before).days if before else None, knew))
            last[word_id] = day
    return answers


def _band(days: int, bands: tuple[tuple[int | None, str], ...]) -> str:
    return next(label for most, label in bands if most is None or days <= most)


def _bars(first: date, counts: Mapping[date, int], forgotten: Mapping[date, int]) -> list[Bar]:
    days = [first + timedelta(days=n) for n in range(DAYS)]
    top = max((counts.get(day, 0) for day in days), default=0) or 1
    return [
        Bar(
            day=day,
            count=counts.get(day, 0),
            forgotten=forgotten.get(day, 0),
            height=round(100 * counts.get(day, 0) / top),
            forgotten_height=round(100 * forgotten.get(day, 0) / top),
        )
        for day in days
    ]


def _recalled(label: str, answers: list[Answer]) -> Share:
    return Share(label, sum(answer.knew for answer in answers), len(answers))


def _chance(word: SavedWord, today: date) -> float:
    """How likely the word is known today; a word not reviewed yet, or forgotten and not known since, counts as not."""
    if word.stability is None or word.difficulty is None or word.reviewed_at is None:
        return 0
    reviewed_on = timezone.localdate(word.reviewed_at)
    if word.due_on <= reviewed_on:
        return 0
    return memory.recall(memory.Memory(word.stability, word.difficulty), (today - reviewed_on).days)


def _strengths(words: list[SavedWord]) -> list[Share]:
    """The words in review by how long it goes between reviews."""
    counted = Counter(
        "not reviewed yet"
        if word.stability is None or word.difficulty is None
        else _band(memory.interval(memory.Memory(word.stability, word.difficulty)), STRENGTHS)
        for word in words
    )
    labels = ["not reviewed yet", *(label for _, label in STRENGTHS)]
    return [Share(label, counted[label], len(words)) for label in labels]


def stats(dictionary: Dictionary, user: User) -> Stats:
    today = timezone.localdate()
    queued = queue(dictionary, user)
    active = [item.word for item in queued if not item.word.paused]
    entries = {item.word.pk: item.entry_id for item in queued}
    rows = (
        Review.objects.filter(word__user=user, word__dictionary=dictionary.slug)
        .order_by("answered_at", "id")
        .values_list("word_id", "answered_at", "knew")
    )
    answers = daily((word_id, timezone.localdate(at), knew) for word_id, at, knew in rows if word_id in entries)
    again = [answer for answer in answers if answer.gap is not None]
    by_gap: dict[str, list[Answer]] = {}
    for answer in again:
        by_gap.setdefault(_band(answer.gap or 0, GAPS), []).append(answer)

    forgotten = Counter(answer.word_id for answer in answers if not answer.knew)
    hard = [(pk, times) for pk, times in forgotten.most_common(HARD) if times > 1]
    found = with_glosses(dictionary.slug, [entries[pk] for pk, _ in hard]) if hard else {}

    return Stats(
        saved=len(queued),
        paused=len(queued) - len(active),
        due=sum(word.due_on <= today for word in active),
        remembered=round(sum(_chance(word, today) for word in active)),
        reviewed=len({answer.word_id for answer in answers}),
        recall=_recalled("", [answer for answer in again if answer.day > today - timedelta(days=RECENT)]),
        past=_bars(
            today - timedelta(days=DAYS - 1),
            Counter(answer.day for answer in answers),
            Counter(answer.day for answer in answers if not answer.knew),
        ),
        coming=_bars(today, Counter(max(word.due_on, today) for word in active), {}),
        gaps=[
            share
            for share in (
                _recalled("the first review", [answer for answer in answers if answer.gap is None]),
                *(_recalled(label, by_gap.get(label, [])) for _, label in GAPS),
            )
            if share.total
        ],
        strengths=_strengths(active),
        hard=[Hard(found[entries[pk]], times) for pk, times in hard],
    )
