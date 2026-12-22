"""The English Wiktionary's English entries, as extracted by wiktextract (https://kaikki.org): one JSON object per line,
gzipped, a line per part of speech and etymology, all of a word's lines together. `read` gives a word at a time: its
entries (one per part of speech, the etymologies joined), and the spellings and inflections that only point at another
word (`liep`-like forms, `o'er`, `fightin'`)."""

import json
import re
from collections import defaultdict
from collections.abc import Iterator
from dataclasses import dataclass, field
from itertools import groupby
from pathlib import Path
from typing import Any

from ..normalize import strip_stress
from .wiktionary import POS, lines

QUOTES_KEPT = 8  # per meaning
USAGES_KEPT = 2  # sentences without a source, per meaning
QUOTE_LENGTH = 1500
REF_LENGTH = 500
ETYMOLOGY_LENGTH = 2000
SYNONYMS_KEPT = 16
MODERN = 1800  # quotations from here on are shown before older ones

# The register and region tags shown beside a meaning (wiktextract's names; a hyphen is shown as a space)
_LABELS = frozenset(
    [
        "obsolete",
        "archaic",
        "dated",
        "historical",
        "rare",
        "uncommon",
        "literary",
        "poetic",
        "formal",
        "informal",
        "colloquial",
        "slang",
        "vulgar",
        "offensive",
        "derogatory",
        "slur",
        "dialectal",
        "regional",
        "nonstandard",
        "humorous",
        "euphemistic",
        "figuratively",
        "idiomatic",
        "proscribed",
        "childish",
        "transitive",
        "intransitive",
        "ambitransitive",
        "reflexive",
        "pronunciation-spelling",
        "contraction",
        "US",
        "UK",
        "British",
        "Southern-US",
        "Northern-US",
        "Midland-US",
        "Southwestern-US",
        "New-England",
        "Appalachia",
        "Texas",
        "African-American-Vernacular-English",
        "Canada",
        "Australia",
        "New-Zealand",
        "India",
        "Ireland",
        "Scotland",
        "Northern-England",
        "England",
        "South-Africa",
        "Commonwealth",
        "Caribbean",
    ]
)
# topics too broad to say anything
_BROAD = frozenset({"sciences", "human-sciences", "natural-sciences", "physical-sciences", "lifestyle", "business"})
_NO_FORMS = frozenset({"table-tags", "inflection-template", "class", "romanization", "canonical"})

_PLACE = (
    "village|town|city|hamlet|locality|barangay|place|suburb|municipality|district|river|county|commune|township"
    "|community|civil parish|parish|province|neighbou?rhood|settlement|suburban area|locale|island|borough|department"
    "|ward|ghost town|mountain|lake|region|sub-?district|prefecture"
)
# a proper noun's meaning that is only a surname, a given name or a place on the map: left out
_PROPER = re.compile(
    r"^(?:A|An|The) (?:[\w-]+ ){0,5}?(?:surname|given name)\b"
    r"|^(?:A|An) (?:(?:small|large|former|rural|tiny|minor|unincorporated|census-designated|civil|coastal|market"
    rf"|suburban|mining|local) )*(?:{_PLACE})\b"
    r"|^(?:A number of|Several|Any of several|One of several|One of various) (?:places|villages|towns|localities)"
    r"|^Places? (?:in|name)\b|^(?:A )?[Pp]lace ?name\b"
)
_YEAR = re.compile(r"(?<![0-9])(1[0-9]{3}|20[0-9]{2})(?![0-9])")  # also "a1420"


@dataclass
class Quote:
    text: str
    ref: str = ""  # empty for a sentence made up to show the use
    translation: str = ""  # of an older or foreign-spelt text
    year: int | None = None


@dataclass
class Sense:
    text: str
    labels: list[str]
    quotes: list[Quote]


@dataclass
class Word:
    """A lemma in one part of speech."""

    lemma: str
    pos: str
    senses: list[Sense] = field(default_factory=list)
    pronunciation: str = ""
    etymologies: list[str] = field(default_factory=list)
    synonyms: list[str] = field(default_factory=list)
    forms: list[tuple[str, str]] = field(default_factory=list)  # (form, space-separated tags)
    russian: list[str] = field(default_factory=list)


@dataclass
class Spelling:
    """An inflection or another spelling of `lemma`, with no meaning of its own."""

    form: str
    pos: str
    lemma: str
    tags: str
    gloss: str  # "Pronunciation spelling of fighting."


def read(path: Path) -> Iterator[tuple[list[Word], list[Spelling]]]:
    entries = (json.loads(line) for line in lines(path))
    english = (data for data in entries if data.get("lang_code") == "en" and data.get("word"))
    for _, group in groupby(english, key=lambda data: data["word"]):
        yield parse(list(group))


def parse(entries: list[dict[str, Any]]) -> tuple[list[Word], list[Spelling]]:
    """One word's lines."""
    words: dict[str, Word] = {}  # by part of speech
    spellings: list[Spelling] = []
    for data in entries:
        lemma, pos = data["word"], data.get("pos", "")
        if pos not in POS:
            continue
        kept: list[dict[str, Any]] = []  # this line's meanings
        for sense in data.get("senses", []):
            glosses = sense.get("glosses") or []
            tags = sense.get("tags", [])
            targets = sense.get("form_of", []) + sense.get("alt_of", [])
            if targets and ("form-of" in tags or "alt-of" in tags):
                kind = " ".join(tag for tag in tags if tag not in {"form-of", "alt-of"})
                for target in targets:
                    if target.get("word"):
                        gloss = glosses[-1] if glosses else ""
                        spellings.append(Spelling(lemma, pos, target["word"], kind, gloss))
            elif glosses and not (pos == "name" and _PROPER.match(glosses[0])):
                kept.append(sense)
        if not kept:
            continue
        word = words.setdefault(pos, Word(lemma, pos))
        word.senses += [Sense(" — ".join(sense["glosses"]), labels(sense), quotes(sense)) for sense in kept]
        word.pronunciation = word.pronunciation or pronunciation(data)
        story = etymology(data.get("etymology_text", ""))
        if story and story not in word.etymologies:
            word.etymologies.append(story)
        word.synonyms = _unique(word.synonyms + synonyms([data, *kept], lemma))[:SYNONYMS_KEPT]
        word.russian = _unique(
            word.russian
            + [
                strip_stress(item["word"])
                for source in [*kept, data]  # per meaning first: they come in the meanings' order
                for item in source.get("translations", [])
                if item.get("lang_code") == "ru" and item.get("word")
            ]
        )
        word.forms += [form for form in forms(data) if form not in word.forms]
    return list(words.values()), spellings


def _unique(items: list[str]) -> list[str]:
    return list(dict.fromkeys(items))


def synonyms(sources: list[dict[str, Any]], lemma: str) -> list[str]:
    """The word's own synonyms, then those from a thesaurus page short enough to show whole: a longer one is listed
    by the alphabet (163 of them for trull), so its beginning says nothing."""
    own: list[str] = []
    pages: defaultdict[str, list[str]] = defaultdict(list)
    for source in sources:
        for item in source.get("synonyms", []):
            text = item.get("word", "")
            if text and text != lemma and not text.startswith("Thesaurus:"):
                page = item.get("source", "")
                (pages[page] if page.startswith("Thesaurus:") else own).append(text)
    return own + [text for listed in pages.values() if len(set(listed)) <= SYNONYMS_KEPT for text in listed]


def labels(sense: dict[str, Any]) -> list[str]:
    register = [tag.replace("-", " ") for tag in sense.get("tags", []) if tag in _LABELS]
    topics = [topic.replace("-", " ") for topic in sense.get("topics", []) if topic not in _BROAD]
    topics = [topic for topic in topics if not any(f" {topic} " in f" {other} " for other in topics if other != topic)]
    return _unique([*register, *topics[:2]])  # not "card games, games"


def quotes(sense: dict[str, Any]) -> list[Quote]:
    """A meaning's quotations (from `MODERN` on first: easier to read), then the made-up sentences."""
    quoted: list[Quote] = []
    used: list[Quote] = []
    for example in sense.get("examples", []):
        text = example.get("text", "").strip()[:QUOTE_LENGTH]
        if not text:
            continue
        ref = example.get("ref", "").strip().rstrip(":")[:REF_LENGTH]
        year = _YEAR.search(ref)
        translation = (example.get("translation") or example.get("english") or "")[:QUOTE_LENGTH]
        quote = Quote(text, ref, translation, int(year[1]) if year else None)
        (quoted if ref else used).append(quote)
    quoted.sort(key=lambda quote: (quote.year or 0) < MODERN)
    return quoted[:QUOTES_KEPT] + used[:USAGES_KEPT]


def pronunciation(data: dict[str, Any]) -> str:
    """The IPA, American where one is marked: the phonemes (`/…/`) rather than a narrow transcription."""
    sounds = [sound for sound in data.get("sounds", []) if sound.get("ipa")]
    phonemic = [sound for sound in sounds if sound["ipa"].startswith("/")] or sounds
    american = [sound for sound in phonemic if {"US", "General-American"} & set(sound.get("tags", []))]
    chosen = american or phonemic
    return str(chosen[0]["ipa"])[:200] if chosen else ""


def etymology(text: str) -> str:
    """The etymology as prose: a leading "Etymology tree" diagram, flattened to one ancestor a line, is cut off."""
    text = text.strip()
    if text.startswith("Etymology tree"):
        rows = text.split("\n")
        start = next(
            (
                number
                for number, row in enumerate(rows)
                if number and (row.startswith(("From ", "Borrowed ", "Inherited ", "Unknown")) or ". " in row)
            ),
            len(rows),
        )
        text = "\n".join(rows[start:])
    return text[:ETYMOLOGY_LENGTH]


def forms(data: dict[str, Any]) -> Iterator[tuple[str, str]]:
    for item in data.get("forms", []):
        tags = item.get("tags", [])
        form = item.get("form", "").strip()
        if _NO_FORMS & set(tags) or form in {"", "-", "—", "no-table-tags"} or form.startswith(("more ", "most ")):
            continue
        yield form, " ".join(tags)
