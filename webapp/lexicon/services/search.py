"""Finding words in a dictionary. One box for every direction: Cyrillic is Russian; anything else is looked up as the
dictionary's own language (the word, or any inflected form of it: `liep` finds `lopen`) and, where the dictionary can be
searched by English, as English at once, and both answers are shown. When nothing matches, the words that start with it
are offered instead, and where the dictionary guesses (`Dictionary.guesses`), another reading of it: the dropped g back
(fightin → fighting), the possessive off (ragman's), or a compound taken apart (bonewhite or rue-tinged → its two
words). Each list comes best first: the strongest match, then the most frequent word."""

from collections.abc import Iterable
from dataclasses import dataclass, field

from django.db.models import BooleanField, ExpressionWrapper, F, Prefetch, Q
from django.db.models.expressions import OrderBy

from ..dictionaries import Dictionary
from ..models import Entry, Form, Gloss, Language, Term
from ..normalize import is_cyrillic, key

LIMIT = 12
GLOSSES_SHOWN = 3  # meanings per language on a result
PART = 3  # the shortest half a compound is split into
_UNRANKED = 10**9


@dataclass
class Found:
    """An entry as a result shows it: its first meanings in each language."""

    entry: Entry
    english: list[str]
    russian: list[str]
    via: str = ""  # the other spelling it was found by, and what that is: "an’: contraction"


@dataclass
class Guess:
    """Another reading of a word nothing matched."""

    reading: str
    words: list[Found]


@dataclass
class Results:
    query: str
    russian_query: bool = False
    words: list[Found] = field(default_factory=list)  # the word itself, or a form of it
    from_english: list[Found] = field(default_factory=list)
    from_russian: list[Found] = field(default_factory=list)
    near: list[Found] = field(default_factory=list)  # words starting with it, when nothing matched
    guess: Guess | None = None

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


def _brief(glosses: list[str]) -> list[str]:
    """The first meanings, as one line joins them: no full stop before its "; ", and a general one not said again
    before the narrower one that repeats it (`Finished. — Of a flower: withering.`)."""
    texts = [text.removesuffix(".") for text in glosses]
    repeated = {text for text in texts for other in texts if other.startswith((f"{text} — ", f"{text}. — "))}
    return [text for text in texts if text not in repeated][:GLOSSES_SHOWN]


def with_glosses(database: str, ids: list[int]) -> dict[int, Found]:
    """The entries by id, as results show them (two queries)."""
    glosses = Gloss.objects.using(database).order_by("lang", "position")
    entries = Entry.objects.using(database).filter(pk__in=ids).prefetch_related(Prefetch("glosses", queryset=glosses))
    found = {}
    for entry in entries:
        meanings = list(entry.glosses.all())
        english = _brief([g.text for g in meanings if g.lang == Language.ENGLISH])
        russian = [g.text for g in meanings if g.lang == Language.RUSSIAN][:GLOSSES_SHOWN]
        found[entry.pk] = Found(entry, english, russian)
    return found


def _terms(database: str, lang: str, word: str) -> list[int]:
    terms = Term.objects.using(database).filter(lang=lang, key=word)
    return _ordered(terms.order_by("-weight", F("entry__rank").asc(nulls_last=True)).values_list("entry_id", flat=True))


def _spelt(database: str, word: str) -> tuple[list[int], dict[int, str]]:
    """The entries written `word`, then those it is a form of; and for the latter, which form it is."""
    entries = Entry.objects.using(database).filter(key=word).order_by(_rank(), "lemma")
    spelt = list(entries.values_list("pk", "lemma")[: LIMIT * 4])
    exact = [pk for pk, lemma in sorted(spelt, key=lambda row: row[1] != row[1].lower())]  # `saw` before `SAW`
    forms = list(
        Form.objects.using(database)
        .filter(key=word)
        .order_by(  # of one word's parts of speech, those the spelling has its own page for come first (o'er)
            F("entry__rank").asc(nulls_last=True),
            ExpressionWrapper(Q(source=Form.SPELLING), output_field=BooleanField()).desc(),
            "id",
        )
        .values_list("entry_id", "form", "tags", "source")[: LIMIT * 4]
    )
    via: dict[int, str] = {}
    for pk, form, tags, _ in sorted(forms, key=lambda row: row[3] != Form.SPELLING):  # its own page says most
        kinds = ", ".join(tag.replace("-", " ") for tag in tags.split())
        if pk not in exact:
            via.setdefault(pk, f"{form}: {kinds}" if kinds else form)
    return _ordered([*exact, *(pk for pk, *_ in forms)]), via


def _compound(database: str, word: str) -> tuple[str, list[int]] | None:
    """`bonewhite` as `bone-white` if that is a word, else as `bone` + `white`: the split into the most common halves.
    A hyphen says where to split, and the word may be written without it."""
    if "-" in word:
        first, _, second = word.partition("-")
        if not (first.isalpha() and second.isalpha()):
            return None
        splits, joined = [(first, second)], [first + second, f"{first} {second}"]
    elif word.isalpha() and len(word) >= 2 * PART:
        splits = [(word[:cut], word[cut:]) for cut in range(PART, len(word) - PART + 1)]
        joined = [f"{first}{between}{second}" for first, second in splits for between in ("-", " ")]
    else:
        return None
    wanted = [*joined, *{half for split in splits for half in split}]
    best: dict[str, tuple[int, int]] = {}  # key -> (rank, entry), the most common entry of it
    entries = Entry.objects.using(database).filter(key__in=wanted).order_by("pk")
    forms = Form.objects.using(database).filter(key__in=wanted).order_by("pk")
    for rows in (entries.values_list("key", "rank", "pk"), forms.values_list("key", "entry__rank", "entry_id")):
        have = set(best)  # a word of its own comes before the same letters as a form
        for found, rank, pk in rows:
            candidate = (rank or _UNRANKED, pk)
            if found not in have and (found not in best or candidate < best[found]):
                best[found] = candidate
    for together in joined:
        if together in best:
            return together, [best[together][1]]
    known = [
        (max(best[first][0], best[second][0]), -min(len(first), len(second)), first, second)
        for first, second in splits
        if first in best and second in best
    ]
    if not known:
        return None
    _, _, first, second = min(known)
    return f"{first} + {second}", [best[first][1], best[second][1]]


def _guess(database: str, word: str) -> tuple[str, list[int]] | None:
    spoken = word.rstrip("'")
    reading = ""
    if word.endswith("'s"):
        reading = word.removesuffix("'s")
    elif len(spoken) > 3 and spoken.endswith("in"):
        reading = spoken + "g"
    if reading:
        ids, _ = _spelt(database, reading)
        if ids:
            return reading, ids
    return _compound(database, word.removesuffix("'s"))


def search(dictionary: Dictionary, query: str) -> Results:
    database = dictionary.slug
    word = key(query)[:200]
    results = Results(query=query.strip(), russian_query=is_cyrillic(word))
    if not word:
        return results
    lists: dict[str, list[int]] = {}
    via: dict[int, str] = {}
    guess = None
    if results.russian_query:
        lists["from_russian"] = _terms(database, Language.RUSSIAN, word)
        if not lists["from_russian"]:
            near = Term.objects.using(database).filter(lang=Language.RUSSIAN, **_starting(word))
            lists["near"] = _ordered(near.order_by("key", "-weight").values_list("entry_id", flat=True)[: LIMIT * 4])
    else:
        lists["words"], via = _spelt(database, word)
        if Language.ENGLISH in dictionary.searched:
            lists["from_english"] = _terms(database, Language.ENGLISH, word)
        if not any(lists.values()):
            if dictionary.guesses:
                guess = _guess(database, word)
            entries = Entry.objects.using(database).filter(**_starting(word))
            lists["near"] = list(entries.order_by(_rank(), "key").values_list("pk", flat=True)[:LIMIT])
    ids = [pk for listed in lists.values() for pk in listed] + (guess[1] if guess else [])
    found = with_glosses(database, ids)
    if dictionary.guesses:
        for pk, how in via.items():
            if pk in found:
                found[pk].via = how
    for name, listed in lists.items():
        setattr(results, name, [found[pk] for pk in listed if pk in found])
    if guess:
        results.guess = Guess(guess[0], [found[pk] for pk in guess[1] if pk in found])
    return results
