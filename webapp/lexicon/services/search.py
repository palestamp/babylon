"""Finding words in a dictionary. One box for every direction: Cyrillic is Russian; anything else is looked up as the
dictionary's own language (the word, or any inflected form of it: `liep` finds `lopen`) and, where the dictionary can be
searched by English, as English at once, and both answers are shown. When nothing matches, the words that start with it
are offered instead, and where the dictionary guesses (`Dictionary.guesses`), another reading of it: the dropped g back
(fightin → fighting), the possessive off (ragman's), or a compound taken apart (bonewhite or rue-tinged → its two
words). Each list comes best first: the strongest match, then the most frequent word. A query nothing is written as is
read once more without the punctuation around it or a leading article or "to" (`_without_extras`)."""

from collections.abc import Iterable
from dataclasses import dataclass, field
from itertools import batched

from django.db.models import BooleanField, ExpressionWrapper, F, Prefetch, Q
from django.db.models.expressions import OrderBy

from ..dictionaries import DUTCH, Dictionary
from ..models import UNSURE, Entry, Form, Gloss, Language, SavedWord, Term
from ..normalize import is_cyrillic, key

LIMIT = 12
BATCH = 1000  # lemmas looked up at once
GLOSSES_SHOWN = 3  # meanings per language on a result
PART = 3  # the shortest half a compound is split into
_UNRANKED = 10**9

_PUNCTUATION = '"“”„«»‘.,;:!?()[]{}'  # not an apostrophe: 'em, sanctionin'
_PARTICLES = {"to", "the", "a", "an"}
_DUTCH_PARTICLES = {"de", "het", "een", "'t"}

# A form's tags that say it is inflected, and those that say it is another spelling.
_INFLECTED = frozenset(
    [
        "past",
        "present",
        "plural",
        "singular",
        "participle",
        "gerund",
        "comparative",
        "superlative",
        "diminutive",
        "imperative",
        "infinitive",
    ]
)
_SPELT_OTHERWISE = frozenset(
    [
        "alternative",
        "misspelling",
        "abbreviation",
        "contraction",
        "initialism",
        "ellipsis",
        "clipping",
        "pronunciation-spelling",
    ]
)
# rows left aside when a form has others: rarer uses would contradict the everyday one
_MARKED = frozenset(["archaic", "dated", "obsolete", "formal", "Flanders", "colloquial"])
# GiGaNT-Molex's tags: `VRB(finiteness=fin,mood=ind,tense=past,NA=sg,PA=1)`
_MOLEX = {
    "tense=past": "past",
    "tense=pres": "present",
    "NA=sg": "singular",
    "NA=pl": "plural",
    "number=sg": "singular",
    "number=pl": "plural",
    "degree=comp": "comparative",
    "degree=sup": "superlative",
    "finiteness=part": "participle",
    "finiteness=inf": "infinitive",
}


@dataclass
class Found:
    """An entry as a result shows it: its first meanings in each language."""

    entry: Entry
    english: list[str]  # trusted translations
    russian: list[str]
    unsure_english: list[str]  # reverse or inferred ones, only where there is no trusted one
    unsure_russian: list[str]
    via: str = ""  # why it matched: "liep · past singular of lopen", or a spelling: "an’: contraction"
    # what the person looking keeps of it, filled in by `words.mark_saved`
    kept: SavedWord | None = None
    needs_cue: bool = False  # saved, but it waits for a note to be reviewed
    rows: list[str] = field(default_factory=list)  # where it is listed: "w-12", a section and its entry


@dataclass
class Guess:
    """Another reading of a word nothing matched."""

    reading: str
    words: list[Found]


@dataclass
class Results:
    query: str
    reading: str = ""  # what was looked up instead: "huis" for "het huis"
    russian_query: bool = False
    words: list[Found] = field(default_factory=list)  # the word itself, or a form of it
    from_english: list[Found] = field(default_factory=list)
    from_russian: list[Found] = field(default_factory=list)
    near: list[Found] = field(default_factory=list)  # words starting with it, when nothing matched
    guess: Guess | None = None

    @property
    def found(self) -> bool:
        return bool(self.words or self.from_english or self.from_russian)

    @property
    def sections(self) -> dict[str, list[Found]]:
        """Every list, by the letter that keeps its rows' ids apart (`partials/results.html`)."""
        return {
            "w": self.words,
            "e": self.from_english,
            "r": self.from_russian,
            "g": self.guess.words if self.guess else [],
            "n": self.near,
        }

    @property
    def looked_up(self) -> str:
        return self.reading or self.query


def _rank() -> OrderBy:
    return F("rank").asc(nulls_last=True)


def _starting(word: str) -> dict[str, str]:
    """A prefix match the key's index can serve (LIKE can't: SQLite's is case-insensitive)."""
    return {"key__gte": word, "key__lt": word + "\U0010ffff"}


def _ordered(ids: Iterable[int]) -> list[int]:
    return list(dict.fromkeys(ids))[:LIMIT]


def first_meanings(glosses: list[str]) -> list[str]:
    """The first meanings, as one line joins them: no full stop before its "; ", and a general one not said again
    before the narrower one that repeats it (`Finished. — Of a flower: withering.`)."""
    texts = [text.removesuffix(".") for text in glosses]
    repeated = {text for text in texts for other in texts if other.startswith((f"{text} — ", f"{text}. — "))}
    return [text for text in texts if text not in repeated][:GLOSSES_SHOWN]


def sure_or_unsure(glosses: list[Gloss], lang: str) -> tuple[list[Gloss], list[Gloss]]:
    """The meanings in `lang`: the trusted ones, and the others."""
    spoken = [gloss for gloss in glosses if gloss.lang == lang]
    return [g for g in spoken if g.evidence not in UNSURE], [g for g in spoken if g.evidence in UNSURE]


def entry_ids(database: str, words: Iterable[tuple[str, str]]) -> dict[tuple[str, str], int]:
    """The entries of (lemma, part of speech) pairs, those the dictionary holds: a query per `BATCH` lemmas."""
    wanted = set(words)
    found: dict[tuple[str, str], int] = {}
    for lemmas in batched(sorted({lemma for lemma, _ in wanted}), BATCH, strict=False):
        held = Entry.objects.using(database).filter(lemma__in=lemmas).values_list("pk", "lemma", "pos")
        found |= {(lemma, pos): pk for pk, lemma, pos in held if (lemma, pos) in wanted}
    return found


def with_glosses(database: str, ids: list[int]) -> dict[int, Found]:
    """The entries by id, as results show them (two queries)."""
    glosses = Gloss.objects.using(database).order_by("lang", "position")
    entries = Entry.objects.using(database).filter(pk__in=ids).prefetch_related(Prefetch("glosses", queryset=glosses))
    found = {}
    for entry in entries:
        meanings = list(entry.glosses.all())
        english, unsure_english = sure_or_unsure(meanings, Language.ENGLISH)
        russian, unsure_russian = sure_or_unsure(meanings, Language.RUSSIAN)
        found[entry.pk] = Found(
            entry,
            first_meanings([g.text for g in english]),
            [g.text for g in russian][:GLOSSES_SHOWN],
            [] if english else first_meanings([g.text for g in unsure_english]),
            [] if russian else [g.text for g in unsure_russian][:GLOSSES_SHOWN],
        )
    return found


def _terms(database: str, lang: str, word: str) -> list[int]:
    terms = Term.objects.using(database).filter(lang=lang, key=word)
    return _ordered(terms.order_by("-weight", F("entry__rank").asc(nulls_last=True)).values_list("entry_id", flat=True))


Row = tuple[str, str, str]  # a form as found: how it is written, its tags, its source


def _spelt(database: str, word: str) -> tuple[list[int], dict[int, list[Row]]]:
    """The entries written `word`, then those it is a form of; and for the latter, the rows that say which form."""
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
    via: dict[int, list[Row]] = {}
    for pk, form, tags, source in sorted(forms, key=lambda row: row[3] != Form.SPELLING):  # its own page says most
        if pk not in exact:
            via.setdefault(pk, []).append((form, tags, source))
    return _ordered([*exact, *(pk for pk, *_ in forms)]), via


def _features(tags: str) -> set[str]:
    """What a form's tags say, in one vocabulary for Wiktionary's and Molex's."""
    if "(" not in tags:
        return set(tags.split())
    parts = tags.partition("(")[2].removesuffix(")").split(",")
    return {_MOLEX[part] for part in parts if part in _MOLEX}


def _which_form(rows: list[set[str]]) -> str:
    """ "past singular", from every row of one form: only what no row contradicts, "" if that is nothing. Never the
    person."""
    if not rows:
        return ""  # `grote`: its row says "definite positive", neither of them an inflection told here
    rows = [row for row in rows if not row & _MARKED] or rows

    def only(*values: str) -> str:
        found = {value for row in rows for value in values if value in row}
        return found.pop() if len(found) == 1 else ""

    degree = only("comparative", "superlative")
    said = [degree, only("diminutive"), only("past", "present")]
    if all("participle" in row for row in rows):
        said.append("participle")
    elif all("gerund" in row for row in rows):
        said.append("gerund")
    elif not degree and not any("participle" in row for row in rows):  # `groter` is no "singular"
        said.append(only("singular", "plural"))
    return " ".join(filter(None, said))


def _why(dictionary: Dictionary, lemma: str, rows: list[Row]) -> str:
    """Why a word that isn't written as asked matched. Where the dictionary guesses (English), another spelling says
    what kind it is."""
    form, tags, _ = rows[0]
    features = [_features(row_tags) for _, row_tags, _ in rows]
    inflected = [found for found in features if found & _INFLECTED and not found & _SPELT_OTHERWISE]
    if dictionary.guesses and not (features[0] & _INFLECTED and not features[0] & _SPELT_OTHERWISE):
        kinds = ", ".join(tag.replace("-", " ") for tag in tags.split())
        return f"{form}: {kinds}" if kinds else form
    return f"{form} · {_which_form(inflected) or 'form'} of {lemma}"


def _without_extras(dictionary: Dictionary, word: str) -> str:
    """`het huis`, `to walk`, `“sanction,”` without what isn't part of the word: "" if nothing is left."""

    def bare(text: str) -> str:
        while True:
            stripped = text.strip(_PUNCTUATION + " ")
            if len(stripped) > 1 and stripped.startswith("'") and stripped.endswith("'"):
                stripped = stripped[1:-1]
            if stripped == text:
                return text
            text = stripped

    text = bare(word)
    first, _, rest = text.partition(" ")
    particles = _PARTICLES | _DUTCH_PARTICLES if dictionary.language == DUTCH.language else _PARTICLES
    return bare(rest) if rest and first in particles else text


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
    wanted = [*joined, *{*split for split in splits}]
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


def _exact(dictionary: Dictionary, word: str) -> tuple[dict[str, list[int]], dict[int, list[Row]]]:
    """The lists of entries `word` matches as it stands, and why those that are written otherwise did."""
    database = dictionary.slug
    if is_cyrillic(word):
        return {"from_russian": _terms(database, Language.RUSSIAN, word)}, {}
    words, via = _spelt(database, word)
    lists = {"words": words}
    if Language.ENGLISH in dictionary.searched:
        lists["from_english"] = _terms(database, Language.ENGLISH, word)
    return lists, via


def _near(database: str, word: str) -> list[int]:
    """The entries starting with `word`."""
    if is_cyrillic(word):
        terms = Term.objects.using(database).filter(lang=Language.RUSSIAN, **_starting(word))
        return _ordered(terms.order_by("key", "-weight").values_list("entry_id", flat=True)[: LIMIT * 4])
    entries = Entry.objects.using(database).filter(**_starting(word))
    return list(entries.order_by(_rank(), "key").values_list("pk", flat=True)[:LIMIT])


def search(dictionary: Dictionary, query: str) -> Results:
    database = dictionary.slug
    word = key(query)[:200]
    results = Results(query=query.strip())
    if not word:
        return results
    lists, via = _exact(dictionary, word)
    guess = None
    if not any(lists.values()):
        bare = _without_extras(dictionary, word)
        if bare and bare != word:
            lists, via = _exact(dictionary, bare)
        else:
            bare = word
        if not any(lists.values()):
            if dictionary.guesses and not is_cyrillic(bare):
                guess = _guess(database, bare)
            # the words starting with all that was typed come first: `a pri` is on the way to `a priori`
            lists["near"] = _near(database, word)
            if not lists["near"] and bare != word:
                lists["near"] = _near(database, bare)
                results.reading = bare if lists["near"] or guess else ""
        else:
            results.reading = bare
        word = bare
    results.russian_query = is_cyrillic(word)
    ids = [*listed for listed in lists.values()] + (guess[1] if guess else [])
    found = with_glosses(database, ids)
    for pk, rows in via.items():
        if pk in found:
            found[pk].via = _why(dictionary, found[pk].entry.lemma, rows)
    for name, listed in lists.items():
        setattr(results, name, [found[pk] for pk in listed if pk in found])
    if guess:
        results.guess = Guess(guess[0], [found[pk] for pk in guess[1] if pk in found])
    return results
