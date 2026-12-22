"""Finding words in a dictionary. One box for every direction: Cyrillic is Russian; anything else is looked up as the
dictionary's own language (the word, or any inflected form of it: `liep` finds `lopen`) and, where the dictionary can be
searched by English, as English at once, and both answers are shown. When nothing matches, the words that start with it
are offered instead. Each list comes best first: the strongest match, then the most frequent word."""

from collections.abc import Iterable
from dataclasses import dataclass, field

from django.db.models import F, Prefetch
from django.db.models.expressions import OrderBy

from ..dictionaries import Dictionary
from ..models import Entry, Form, Gloss, Language, Term
from ..normalize import is_cyrillic, key

LIMIT = 12
GLOSSES_SHOWN = 3  # meanings per language on a result


@dataclass
class Found:
    """An entry as a result shows it: its first meanings in each language."""

    entry: Entry
    english: list[str]
    russian: list[str]


@dataclass
class Results:
    query: str
    russian_query: bool = False
    words: list[Found] = field(default_factory=list)  # the word itself, or a form of it
    from_english: list[Found] = field(default_factory=list)
    from_russian: list[Found] = field(default_factory=list)
    near: list[Found] = field(default_factory=list)  # words starting with it, when nothing matched

    @property
    def found(self) -> bool:
        return bool(self.words or self.from_english or self.from_russian)


def _rank() -> OrderBy:
    return F("rank").asc(nulls_last=True)


def _starting(word: str) -> dict[str, str]:
    """A prefix match the key's index can serve (LIKE can't: SQLite's is case-insensitive)."""
    return {"key__gte": word, "key__lt": word + "\U0010ffff"}


def _ordered(ids: Iterable[int]) -> list[int]:
    return list(dict.fromkeys(ids))[:LIMIT]


def with_glosses(database: str, ids: list[int]) -> dict[int, Found]:
    """The entries by id, as results show them (two queries)."""
    glosses = Gloss.objects.using(database).order_by("lang", "position")
    entries = Entry.objects.using(database).filter(pk__in=ids).prefetch_related(Prefetch("glosses", queryset=glosses))
    found = {}
    for entry in entries:
        meanings = list(entry.glosses.all())
        english = [g.text for g in meanings if g.lang == Language.ENGLISH][:GLOSSES_SHOWN]
        russian = [g.text for g in meanings if g.lang == Language.RUSSIAN][:GLOSSES_SHOWN]
        found[entry.pk] = Found(entry, english, russian)
    return found


def _terms(database: str, lang: str, word: str) -> list[int]:
    terms = Term.objects.using(database).filter(lang=lang, key=word)
    return _ordered(terms.order_by("-weight", F("entry__rank").asc(nulls_last=True)).values_list("entry_id", flat=True))


def search(dictionary: Dictionary, query: str) -> Results:
    database = dictionary.slug
    word = key(query)[:200]
    results = Results(query=query.strip(), russian_query=is_cyrillic(word))
    if not word:
        return results
    entries = Entry.objects.using(database)
    lists: dict[str, list[int]] = {}
    if results.russian_query:
        lists["from_russian"] = _terms(database, Language.RUSSIAN, word)
        if not lists["from_russian"]:
            near = Term.objects.using(database).filter(lang=Language.RUSSIAN, **_starting(word))
            lists["near"] = _ordered(near.order_by("key", "-weight").values_list("entry_id", flat=True)[: LIMIT * 4])
    else:
        exact = entries.filter(key=word).order_by(_rank(), "lemma").values_list("pk", flat=True)
        forms = (
            Form.objects.using(database)
            .filter(key=word)
            .order_by(F("entry__rank").asc(nulls_last=True))
            .values_list("entry_id", flat=True)
        )
        lists["words"] = _ordered([*exact[:LIMIT], *forms[: LIMIT * 4]])
        if Language.ENGLISH in dictionary.searched:
            lists["from_english"] = _terms(database, Language.ENGLISH, word)
        if not any(lists.values()):
            lists["near"] = list(
                entries.filter(**_starting(word)).order_by(_rank(), "key").values_list("pk", flat=True)[:LIMIT]
            )
    found = with_glosses(database, [pk for ids in lists.values() for pk in ids])
    for name, ids in lists.items():
        setattr(results, name, [found[pk] for pk in ids if pk in found])
    return results
