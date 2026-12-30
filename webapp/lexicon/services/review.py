"""Reviewing saved words: a person's queue in one dictionary (each has its own, never mixed), the card on top of it,
and an answer. The maths is `memory.py`'s.

A paused word is in no queue and its card can't be answered; resumed, it comes up by the date it had. A word is due from its `due_on`, in calendar days of the site's time zone. The queue runs from the longest overdue; a
word forgotten today stays due and goes to the back until it is known. Only a day's first answer changes what is
remembered of a word; the later ones only say whether it is finished for today."""

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from itertools import batched

from django.contrib.auth.models import User
from django.db import transaction
from django.db.models import F, QuerySet
from django.http import Http404
from django.template.defaultfilters import pluralize
from django.utils import timezone

from ..dictionaries import Dictionary
from ..models import Language, Review, SavedWord
from . import google, memory, senses
from .search import Found, entry_ids, first_meanings, sure_or_unsure, with_glosses

AHEAD = 100  # words looked at together for the next day one is due


@dataclass
class Queued:
    word: SavedWord
    entry_id: int


@dataclass
class Card:
    word: SavedWord
    found: Found  # the entry and its first meanings
    machine: dict[str, str]  # lang -> what Google Translate gave
    knew_days: int  # when it would come back if known
    seen: str  # sent back with the answer, so an answer to a card already answered is ignored
    sense: senses.Sense | None  # the one meaning to answer with, if the person chose one
    others: list[str]  # then: the first of the rest


@dataclass
class Turn:
    """What the review page shows."""

    card: Card | None
    left: int  # words still due today
    next_on: date | None  # with nothing left: the next day a word is due, if any


def queue(dictionary: Dictionary, user: User) -> list[Queued]:
    """Every saved word of the dictionary that it still holds, paused ones too, whole, in review order: for the
    statistics alone, which are over all of them."""
    words = list(_in_order(SavedWord.objects.filter(user=user, dictionary=dictionary.slug)))
    ids = entry_ids(dictionary.slug, ((word.lemma, word.pos) for word in words))
    return [Queued(word, ids[word.lemma, word.pos]) for word in words if (word.lemma, word.pos) in ids]


def _active(dictionary: Dictionary, user: User) -> QuerySet[SavedWord]:
    return SavedWord.objects.filter(user=user, dictionary=dictionary.slug, paused=False)


def _in_order(words: QuerySet[SavedWord]) -> QuerySet[SavedWord]:
    return words.order_by("due_on", F("reviewed_at").asc(nulls_first=True), "id")


def due(dictionary: Dictionary, user: User) -> dict[int, int]:
    """The saved words to review today, pk -> entry, in review order: every page's header counts them. Those the dictionary
    no longer holds are left out, so only the due ones' names are read and looked up."""
    waiting = _active(dictionary, user).filter(due_on__lte=timezone.localdate())
    names = list(_in_order(waiting).values_list("pk", "lemma", "pos"))
    held = entry_ids(dictionary.slug, ((lemma, pos) for _, lemma, pos in names))
    return {pk: held[lemma, pos] for pk, lemma, pos in names if (lemma, pos) in held}


def next_due(dictionary: Dictionary, user: User) -> date | None:
    """The next day after today a word is due, if any: for a page that has none to review today."""
    later = _active(dictionary, user).filter(due_on__gt=timezone.localdate())
    names = later.order_by("due_on", "id").values_list("due_on", "lemma", "pos")
    for some in batched(names.iterator(chunk_size=AHEAD), AHEAD, strict=False):
        held = entry_ids(dictionary.slug, ((lemma, pos) for _, lemma, pos in some))
        for day, lemma, pos in some:
            if (lemma, pos) in held:
                return day
    return None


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
    waiting = due(dictionary, user)
    if not waiting:
        return Turn(None, 0, next_due(dictionary, user))
    pk, entry_id = next(iter(waiting.items()))
    word = SavedWord.objects.filter(pk=pk).first()
    found = with_glosses(dictionary.slug, [entry_id]).get(entry_id)
    if word is None or found is None:  # forgotten, or dropped by an import, a moment ago
        return turn(dictionary, user)
    glosses = list(found.entry.glosses.all())
    sense = senses.sense(word, glosses)
    english, _ = sure_or_unsure(glosses, Language.ENGLISH)
    card = Card(
        word=word,
        found=found,
        machine=google.stored(dictionary, word.lemma, word.pos),
        knew_days=memory.interval(_memory_after(word, timezone.localdate(), knew=True)),
        seen=stamp(word),
        sense=sense,
        others=first_meanings([gloss.text for gloss in english if gloss != sense.gloss]) if sense else [],
    )
    return Turn(card, len(waiting), None)


def answer(
    dictionary: Dictionary, user: User, pk: int, *, knew: bool, seen: str, now: datetime | None = None
) -> SavedWord | None:
    """Record an answer and schedule the word, which is returned; None if nothing was recorded. `seen` is the card's:
    an answer to a card already answered (a double tap, a page left open) is ignored, and so is one about a word that
    is paused or isn't due."""
    now = now or timezone.now()
    today = timezone.localdate(now)
    with transaction.atomic():
        word = SavedWord.objects.filter(pk=pk, user=user, dictionary=dictionary.slug).first()
        if word is None:
            raise Http404("not a saved word")
        if word.paused or word.due_on > today or seen != stamp(word):
            return None
        after = _memory_after(word, today, knew=knew)
        word.stability, word.difficulty = after.stability, after.difficulty
        word.due_on = today + timedelta(days=memory.interval(after)) if knew else today
        word.reviewed_at = now
        word.save(update_fields=["stability", "difficulty", "due_on", "reviewed_at"])
        Review.objects.create(word=word, answered_at=now, knew=knew)
    return word


def outcome(word: SavedWord | None, *, knew: bool, after: Turn) -> str:
    """What came of an answer, in a line (`word` as `answer` returned it, `after` what the page shows next)."""
    if word is None:
        return "Nothing recorded: that card was answered before, or is no longer due."
    if knew:
        days = (word.due_on - timezone.localdate()).days
        return f"{word.lemma}: back in {days} day{pluralize(days)}."
    if after.card and after.card.word.pk == word.pk:
        return "Last word, try once more."
    return f"{word.lemma}: again today."
