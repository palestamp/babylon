"""A word's page, and what a person keeps: saved words and the ones they looked up."""

from dataclasses import dataclass

from django.contrib.auth.models import User
from django.db import transaction
from django.db.models import Count, QuerySet
from django.http import Http404
from django.utils import timezone

from ..dictionaries import DICTIONARIES, DUTCH, Dictionary
from ..models import Entry, Example, Gloss, Language, Lookup, MachineTranslation, SavedWord
from . import conjugation
from .search import Found, with_glosses

LOOKUPS_KEPT = 100  # per person and dictionary
RECENT_SHOWN = 15
NOTE_LENGTH = 2000


@dataclass
class Detail:
    entry: Entry
    english: list[Gloss]
    russian: list[Gloss]
    examples: list[Example]
    table: conjugation.Table | None
    adjective: dict[str, str]  # inflected, comparative, superlative
    machine: dict[str, str]  # lang -> what Google Translate gave
    others: list[Entry]  # the same word in another part of speech
    kept: SavedWord | None = None  # the person's own, if they saved it


def _first(forms: list[tuple[str, frozenset[str]]], tags: str) -> str:
    wanted = frozenset(tags.split())
    return next((form for form, have in forms if have == wanted), "")


def detail(dictionary: Dictionary, user: User, lemma: str, pos: str) -> Detail:
    database = dictionary.slug
    entry = (
        Entry.objects.using(database)
        .filter(lemma=lemma, pos=pos)
        .prefetch_related("glosses", "examples", "forms")
        .first()
    )
    if entry is None:
        raise Http404("no such word")
    glosses = list(entry.glosses.all())
    forms = [(f.form, f.tag_set) for f in entry.forms.all()]
    table = None
    if entry.pos == "verb" and dictionary == DUTCH:
        pairs = [(f.form, f.tags) for f in entry.forms.all()]
        table = conjugation.build(entry.lemma, pairs, entry.auxiliary, separable=entry.separable)
        if table is None and not entry.separable:
            table = conjugation.generate(entry.lemma, entry.auxiliary)
    adjective = {}
    if entry.pos == "adj":
        adjective = {
            "inflected": _first(forms, "definite positive"),
            "comparative": _first(forms, "comparative"),
            "superlative": _first(forms, "superlative"),
        }
    translations = MachineTranslation.objects.filter(dictionary=database, lemma=lemma, pos=pos)
    machine = dict(translations.values_list("lang", "text"))
    others = list(Entry.objects.using(database).filter(lemma=lemma).exclude(pos=pos).order_by("pos"))
    return Detail(
        entry=entry,
        english=[g for g in glosses if g.lang == Language.ENGLISH],
        russian=[g for g in glosses if g.lang == Language.RUSSIAN],
        examples=list(entry.examples.all()),
        table=table,
        adjective={name: form for name, form in adjective.items() if form},
        machine=machine,
        others=others,
        kept=_own(dictionary, user, lemma, pos).first(),
    )


def _own(dictionary: Dictionary, user: User, lemma: str, pos: str) -> QuerySet[SavedWord]:
    return SavedWord.objects.filter(user=user, dictionary=dictionary.slug, lemma=lemma, pos=pos)


def toggle_saved(dictionary: Dictionary, user: User, lemma: str, pos: str) -> SavedWord | None:
    """Save the word, or forget it (and its note) if it was saved; the saved word as it is now."""
    deleted, _ = _own(dictionary, user, lemma, pos).delete()
    if deleted:  # also a word a later import dropped
        return None
    if not Entry.objects.using(dictionary.slug).filter(lemma=lemma, pos=pos).exists():
        raise Http404("no such word")
    return SavedWord.objects.create(user=user, dictionary=dictionary.slug, lemma=lemma, pos=pos)


def set_note(dictionary: Dictionary, user: User, lemma: str, pos: str, note: str) -> SavedWord:
    """Write the person's note on a word they saved."""
    kept = _own(dictionary, user, lemma, pos).first()
    if kept is None:
        raise Http404("not a saved word")
    kept.note = note.replace("\r\n", "\n").strip()[:NOTE_LENGTH]
    kept.save(update_fields=["note"])
    return kept


@dataclass
class Saved:
    word: SavedWord
    found: Found | None  # None if an import dropped the word


def saved(dictionary: Dictionary, user: User) -> list[Saved]:
    """The person's volume of one dictionary, latest first."""
    words = list(SavedWord.objects.filter(user=user, dictionary=dictionary.slug))
    lemmas = {w.lemma for w in words}
    candidates = Entry.objects.using(dictionary.slug).filter(lemma__in=lemmas).values_list("pk", "lemma", "pos")
    ids = {(lemma, pos): pk for pk, lemma, pos in candidates}
    found = with_glosses(dictionary.slug, list(ids.values()))
    return [Saved(w, found.get(ids.get((w.lemma, w.pos), 0))) for w in words]


@dataclass
class Volume:
    dictionary: Dictionary
    count: int


def volumes(user: User) -> list[Volume]:
    """Every dictionary's volume with the number of words in it (none saved yet: 0)."""
    rows = SavedWord.objects.filter(user=user).order_by().values("dictionary").annotate(count=Count("pk"))
    counts = {row["dictionary"]: row["count"] for row in rows}
    return [Volume(dictionary, counts.get(slug, 0)) for slug, dictionary in DICTIONARIES.items()]


def record_lookup(dictionary: Dictionary, user: User, lemma: str, pos: str) -> None:
    """Remember a word opened from the search results."""
    with transaction.atomic():
        Lookup.objects.update_or_create(
            user=user, dictionary=dictionary.slug, lemma=lemma, pos=pos, defaults={"looked_up_at": timezone.now()}
        )
        own = Lookup.objects.filter(user=user, dictionary=dictionary.slug)
        Lookup.objects.filter(pk__in=list(own.values_list("pk", flat=True)[LOOKUPS_KEPT:])).delete()


def recent(dictionary: Dictionary, user: User) -> list[Lookup]:
    return list(Lookup.objects.filter(user=user, dictionary=dictionary.slug)[:RECENT_SHOWN])
