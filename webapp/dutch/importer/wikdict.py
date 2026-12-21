"""WikDict (https://www.wikdict.com): bilingual SQLite files built from several Wiktionary editions (via DBnary), so
they hold pairs no single edition has. Some rows are inferred through other languages: those have `is_good` 0 and a
score, and the low-scored ones are noise (`vormen` → "Завершать"), so they are dropped below `MIN_SCORE`.

`nl-ru.sqlite3` and `nl-en.sqlite3` translate Dutch words; `ru-nl` and `en-nl` give the Dutch words for a Russian or an
English one."""

import re
import sqlite3
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from ..normalize import strip_stress

MIN_SCORE = 1.0  # an inferred row below this is left out

# WikDict's part of speech (the `__pos__` of a lexentry, per edition) → wiktextract's
_POS = {
    "noun": "noun",
    "сущ": "noun",
    "Noun": "noun",
    "verb": "verb",
    "гл": "verb",
    "Verb": "verb",
    "adjc": "adj",
    "прил": "adj",
    "Adjective": "adj",
    "adverb": "adv",
    "adv": "adv",
    "Adverb": "adv",
    "name": "name",
    "Proper_noun": "name",
    "num": "num",
    "числ": "num",
    "interj": "intj",
    "Interjection": "intj",
    "prep": "prep",
    "Preposition": "prep",
    "conj": "conj",
    "мест": "pron",
    "phrase": "phrase",
    "Phrase": "phrase",
}
_LINK = re.compile(r"\[\[(?:[^|\]]*\|)?([^\]]*)\]\]")
_BRACKETED = re.compile(r"\([^)]*\)")


@dataclass
class Pair:
    word: str  # the headword: Dutch in nl-*, Russian or English in *-nl
    pos: str | None
    translations: list[str]
    good: bool  # straight from a Wiktionary translation table, not inferred


def clean(text: str) -> str:
    """A translation as shown: wiki links unwrapped, stress marks dropped, bracketed notes removed."""
    text = strip_stress(_LINK.sub(r"\1", text))
    return " ".join(_BRACKETED.sub("", text).split()).strip(" ,;")


def read(path: Path) -> Iterator[Pair]:
    connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        rows = connection.execute("SELECT lexentry, written_rep, trans_list, score, is_good FROM translation")
        for lexentry, word, translations, score, is_good in rows:
            if not word or not translations or (not is_good and (score or 0) < MIN_SCORE):
                continue
            parts = (lexentry or "").split("__")
            pos = _POS.get(parts[1]) if len(parts) > 1 else None
            # unwrap links before splitting: their | is not the list's (`[[уютный|ую́тный]] | уют`)
            cleaned = [c for c in (clean(t) for t in _LINK.sub(r"\1", translations).split("|")) if c]
            if cleaned:
                yield Pair(clean(word), pos, cleaned, bool(is_good))
    finally:
        connection.close()
