"""A word's page, and what a person keeps: saved words and the ones they looked up."""

from dataclasses import dataclass

from django.contrib.auth.models import User
from django.db import transaction
from django.http import Http404
from django.utils import timezone

from ..models import Entry, Example, Gloss, Language, Lookup, MachineTranslation, SavedWord
from ..routers import DATABASE
from . import conjugation
from .search import Found, with_glosses

LOOKUPS_KEPT = 100
RECENT_SHOWN = 15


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
    saved: bool = False


def _first(forms: list[tuple[str, frozenset[str]]], tags: str) -> str:
    wanted = frozenset(tags.split())
    return next((form for form, have in forms if have == wanted), "")


def detail(user: User, lemma: str, pos: str) -> Detail:
    entry = (
        Entry.objects.using(DATABASE)
        .filter(lemma=lemma, pos=pos)
        .prefetch_related("glosses", "examples", "forms")
        .first()
    )
    if entry is None:
        raise Http404("no such word")
    glosses = list(entry.glosses.all())
    forms = [(f.form, f.tag_set) for f in entry.forms.all()]
    table = None
    if entry.pos == "verb":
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
    machine = dict(MachineTranslation.objects.filter(lemma=lemma, pos=pos).values_list("lang", "text"))
    others = list(Entry.objects.using(DATABASE).filter(lemma=lemma).exclude(pos=pos).order_by("pos"))
    return Detail(
        entry=entry,
        english=[g for g in glosses if g.lang == Language.ENGLISH],
        russian=[g for g in glosses if g.lang == Language.RUSSIAN],
        examples=list(entry.examples.all()),
        table=table,
        adjective={name: form for name, form in adjective.items() if form},
        machine=machine,
        others=others,
        saved=SavedWord.objects.filter(user=user, lemma=lemma, pos=pos).exists(),
    )


def toggle_saved(user: User, lemma: str, pos: str) -> bool:
    """Save the word, or forget it if it was saved; whether it is saved now."""
    if not Entry.objects.using(DATABASE).filter(lemma=lemma, pos=pos).exists():
        raise Http404("no such word")
    deleted, _ = SavedWord.objects.filter(user=user, lemma=lemma, pos=pos).delete()
    if deleted:
        return False
    SavedWord.objects.create(user=user, lemma=lemma, pos=pos)
    return True


@dataclass
class Saved:
    word: SavedWord
    found: Found | None  # None if an import dropped the word


def saved(user: User) -> list[Saved]:
    words = list(SavedWord.objects.filter(user=user))
    lemmas = {w.lemma for w in words}
    candidates = Entry.objects.using(DATABASE).filter(lemma__in=lemmas).values_list("pk", "lemma", "pos")
    ids = {(lemma, pos): pk for pk, lemma, pos in candidates}
    found = with_glosses(list(ids.values()))
    return [Saved(w, found.get(ids.get((w.lemma, w.pos), 0))) for w in words]


def record_lookup(user: User, lemma: str, pos: str) -> None:
    """Remember a word opened from the search results."""
    with transaction.atomic():
        Lookup.objects.update_or_create(user=user, lemma=lemma, pos=pos, defaults={"looked_up_at": timezone.now()})
        stale = Lookup.objects.filter(user=user).values_list("pk", flat=True)[LOOKUPS_KEPT:]
        Lookup.objects.filter(pk__in=list(stale)).delete()


def recent(user: User) -> list[Lookup]:
    return list(Lookup.objects.filter(user=user)[:RECENT_SHOWN])
