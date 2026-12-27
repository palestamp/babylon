"""Reviewing saved words: a person's queue in one dictionary (each has its own, never mixed), the card on top of it,
and an answer. The maths is `memory.py`'s.

A word is due from its `due_on`, in calendar days of the site's time zone. The queue runs from the longest overdue; a
word forgotten today stays due and goes to the back until it is known. Only a day's first answer changes what is
remembered of a word; the later ones only say whether it is finished for today."""

from dataclasses import dataclass
from datetime import date, datetime, timedelta

from django.contrib.auth.models import User
from django.db import transaction
from django.db.models import F
from django.http import Http404
from django.utils import timezone

from ..dictionaries import Dictionary
from ..models import Entry, MachineTranslation, Review, SavedWord
from . import memory
from .search import Found, with_glosses


@dataclass
class Queued:
    word: SavedWord
    entry_id: int


@dataclass
class Standing:
    """Where a person's review of a dictionary stands: every page's header counts it."""

    due: int  # words to review today
    next_on: date | None  # with none: the next day a word is due, if any


@dataclass
class Card:
    word: SavedWord
    found: Found  # the entry and its first meanings
    machine: dict[str, str]  # lang -> what Google Translate gave
    knew_days: int  # when it would come back if known
    seen: str  # sent back with the answer, so an answer to a card already answered is ignored


@dataclass
class Turn:
    """What the review page shows."""

    card: Card | None
    left: int  # words still due today
    next_on: date | None  # with nothing left: the next day a word is due, if any


def _queue(dictionary: Dictionary, user: User) -> list[Queued]:
    """Every saved word of the dictionary that it still holds, in review order (two queries)."""
    words = list(
        SavedWord.objects.filter(user=user, dictionary=dictionary.slug).order_by(
            "due_on", F("reviewed_at").asc(nulls_first=True), "id"
        )
    )
    lemmas = {word.lemma for word in words}
    held = Entry.objects.using(dictionary.slug).filter(lemma__in=lemmas).values_list("pk", "lemma", "pos")
    ids = {(lemma, pos): pk for pk, lemma, pos in held}
    return [Queued(word, ids[word.lemma, word.pos]) for word in words if (word.lemma, word.pos) in ids]


def standing(dictionary: Dictionary, user: User) -> Standing:
    today = timezone.localdate()
    days = [queued.word.due_on for queued in _queue(dictionary, user)]
    due = sum(day <= today for day in days)
    return Standing(due, min(days) if days and not due else None)


def stamp(word: SavedWord) -> str:
    """What a card says it has seen of a word: when it was last answered."""
    return word.reviewed_at.isoformat() if word.reviewed_at else ""


def _memory_after(word: SavedWord, today: date, *, knew: bool) -> memory.Memory:
    """What is remembered of a word once it is answered today."""
    if word.stability is None or word.difficulty is None or word.reviewed_at is None:
        return memory.after(None, 0, knew=knew)
    before = memory.Memory(word.stability, word.difficulty)
    days = (today - timezone.localdate(word.reviewed_at)).days
    return memory.after(before, days, knew=knew) if days > 0 else before  # answered already today: no change


def turn(dictionary: Dictionary, user: User) -> Turn:
    today = timezone.localdate()
    queue = _queue(dictionary, user)
    waiting = [queued for queued in queue if queued.word.due_on <= today]
    if not waiting:
        return Turn(None, 0, queue[0].word.due_on if queue else None)
    word = waiting[0].word
    translations = MachineTranslation.objects.filter(dictionary=dictionary.slug, lemma=word.lemma, pos=word.pos)
    card = Card(
        word=word,
        found=with_glosses(dictionary.slug, [waiting[0].entry_id])[waiting[0].entry_id],
        machine=dict(translations.values_list("lang", "text")),
        knew_days=memory.interval(_memory_after(word, today, knew=True)),
        seen=stamp(word),
    )
    return Turn(card, len(waiting), None)


def answer(dictionary: Dictionary, user: User, pk: int, *, knew: bool, seen: str, now: datetime | None = None) -> None:
    """Record an answer and schedule the word. `seen` is the card's: an answer to a card already answered (a double
    tap, a page left open) is ignored, and so is one about a word that isn't due."""
    now = now or timezone.now()
    today = timezone.localdate(now)
    with transaction.atomic():
        word = SavedWord.objects.filter(pk=pk, user=user, dictionary=dictionary.slug).first()
        if word is None:
            raise Http404("not a saved word")
        if word.due_on > today or seen != stamp(word):
            return
        after = _memory_after(word, today, knew=knew)
        word.stability, word.difficulty = after.stability, after.difficulty
        word.due_on = today + timedelta(days=memory.interval(after)) if knew else today
        word.reviewed_at = now
        word.save(update_fields=["stability", "difficulty", "due_on", "reviewed_at"])
        Review.objects.create(word=word, answered_at=now, knew=knew)
