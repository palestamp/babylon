"""Building the English dictionary's database from the downloaded sources, in one transaction.

1. English Wiktionary (its English entries, `english_wiktionary.py`): every word but bare surnames, given names and
   places, with its meanings, their register labels and quotations, pronunciation, etymology, synonyms, inflections and
   Russian translations. Inflections and other spellings that have no meaning of their own (`o'er`, `fightin'`) become
   forms of their word.
2. Russian Wiktionary and WikDict: more Russian meanings, and the Russian words that find an entry.
3. The frequency list: each entry's rank, by its lemma or any of its inflections.

It is large (some 700,000 entries), so nothing is kept per entry in memory: the spellings wait in a temporary table
for their words, and the Russian sources find entries with queries."""

from collections.abc import Callable
from functools import lru_cache, partial
from pathlib import Path
from typing import Any

from django.db import connections, transaction

from ..dictionaries import ENGLISH
from ..models import Entry, Example, Form, Gloss, Language
from ..normalize import key
from . import english_wiktionary
from .base import BATCH, RU_OWN, SOURCE_WIKTIONARY, Builder, Report
from .download import KAIKKI, RUSSIAN_WIKTIONARY, Sources

FREQUENCY = "https://raw.githubusercontent.com/hermitdave/FrequencyWords/master/content/2018/en/en_50k.txt"
# the forms whose frequency counts as the word's: its own inflections, not other spellings (or a rare word spelt like a
# common one would pass for common)
COUNTED_FORMS = f"o.source = '{SOURCE_WIKTIONARY}' AND instr(o.tags, 'alternative') = 0"
LOOKUPS_CACHED = 100_000


class EnglishSources(Sources):
    """Where each of English's downloaded files is."""

    wikdict_pairs = ("en-ru", "ru-en")

    @property
    def english(self) -> Path:
        return self.folder / "wiktionary-en.jsonl.gz"

    @property
    def frequency(self) -> Path:
        return self.folder / "frequency-en.txt"

    def files(self) -> list[tuple[str, Path]]:
        # kaikki.org marks its per-language files as deprecated: the successor is the full raw dump, filtered on
        # `lang_code` "en" (which `english_wiktionary.read` already does)
        return [
            (f"{KAIKKI}/English/kaikki.org-dictionary-English.jsonl.gz", self.english),
            (RUSSIAN_WIKTIONARY, self.russian),
            (FREQUENCY, self.frequency),
        ]


class EnglishBuilder(Builder):
    def __init__(self, say: Callable[[str], None]) -> None:
        super().__init__(ENGLISH.slug, say)
        self.spellings: list[tuple[str, str, str, str, str, str, str]] = []  # waiting for the temporary table
        self._entries = lru_cache(maxsize=LOOKUPS_CACHED)(self._find_entries)

    def remember(self, entry: Entry) -> None:
        """No maps: `resolve` asks the database."""

    def resolve(self, lemma: str, pos: str | None) -> list[int]:
        if pos == "verb":
            lemma = lemma.removeprefix("to ")
        found = self._entries("lemma", lemma)
        if not found and lemma == lemma.lower():  # a name is not the common word spelt like it (Trull, trull)
            found = self._entries("key", key(lemma))
        same = [pk for pk, part in found if part == pos]
        if same or pos == "name":
            return same
        return [pk for pk, _ in found]

    def _find_entries(self, column: str, value: str) -> tuple[tuple[int, str], ...]:
        with connections[self.database].cursor() as cursor:
            cursor.execute(f"SELECT id, pos FROM lexicon_entry WHERE {column} = %s", [value])  # noqa: S608
            return tuple(cursor.fetchall())

    # ---- the English Wiktionary ----

    def read_english(self, path: Path) -> None:
        with connections[self.database].cursor() as cursor:
            cursor.execute(
                "CREATE TEMP TABLE spelling"
                " (form TEXT, key TEXT, pos TEXT, lemma TEXT, lemma_key TEXT, tags TEXT, gloss TEXT)"
            )
        for words, spellings in english_wiktionary.read(path):
            for word in words:
                entry = Entry(
                    lemma=word.lemma,
                    pos=word.pos,
                    pronunciation=word.pronunciation,
                    etymology="\n\n".join(word.etymologies),
                    synonyms="\n".join(word.synonyms),
                    sources=SOURCE_WIKTIONARY,
                )
                self.new_entry(entry, partial(self.word_rows, word=word))
            self.spellings += [(s.form, key(s.form), s.pos, s.lemma, key(s.lemma), s.tags, s.gloss) for s in spellings]
            if len(self.spellings) >= BATCH:
                self.keep_spellings()
        self.flush_entries()
        self.flush_rows()
        self.keep_spellings()
        self.link_spellings()

    def word_rows(self, pk: int, word: english_wiktionary.Word) -> None:
        for position, sense in enumerate(word.senses):
            gloss = Gloss(
                entry_id=pk,
                lang=Language.ENGLISH,
                text=sense.text,
                labels=", ".join(sense.labels)[:200],
                position=position,
                source=SOURCE_WIKTIONARY,
            )
            self.add(gloss)
            for number, quote in enumerate(sense.quotes):
                self.add(
                    Example(
                        entry_id=pk,
                        gloss=gloss,
                        text=quote.text,
                        translation=quote.translation,
                        ref=quote.ref,
                        year=quote.year,
                        position=number,
                    )
                )
        for form, tags in word.forms:
            self.add_form(pk, form, tags, SOURCE_WIKTIONARY)
        if word.russian:
            self.russian[pk] += [(RU_OWN, text) for text in word.russian]

    # ---- spellings that point at another word ----

    def keep_spellings(self) -> None:
        with connections[self.database].cursor() as cursor:
            cursor.executemany("INSERT INTO spelling VALUES (%s, %s, %s, %s, %s, %s, %s)", self.spellings)
        self.spellings = []

    def link_spellings(self) -> None:
        """Make each spelling a form of its word; one whose word isn't in the dictionary gets an entry of its own."""
        insert = (
            "INSERT OR IGNORE INTO lexicon_form (entry_id, form, key, tags, source)"
            f" SELECT %s, s.form, s.key, s.tags, '{Form.SPELLING}' FROM spelling s"  # noqa: S608
        )
        unknown = "NOT EXISTS (SELECT 1 FROM lexicon_entry x WHERE x.lemma = s.lemma"
        with connections[self.database].cursor() as cursor:
            # the same part of speech of the word it names
            cursor.execute(insert % "e.id" + " JOIN lexicon_entry e ON e.lemma = s.lemma AND e.pos = s.pos")
            # another, when that one has no meanings
            cursor.execute(
                insert % "e.id" + f" JOIN lexicon_entry e ON e.lemma = s.lemma WHERE {unknown} AND x.pos = s.pos)"
            )
            # the word named is itself only a form (fightin' → fighting → fight), written just so
            cursor.execute(
                insert % "f.entry_id"
                + f" JOIN lexicon_form f ON f.key = s.lemma_key AND f.form = s.lemma WHERE {unknown})"
            )
            cursor.execute(
                "SELECT s.form, s.pos, s.gloss, s.tags FROM spelling s WHERE s.gloss != ''"
                " AND NOT EXISTS (SELECT 1 FROM lexicon_entry e WHERE e.key = s.key)"
                " AND NOT EXISTS (SELECT 1 FROM lexicon_form f WHERE f.key = s.key)"
                " GROUP BY s.form, s.pos"
            )
            orphans = cursor.fetchall()
            cursor.execute("DROP TABLE spelling")
        for form, pos, gloss, tags in orphans:
            word = english_wiktionary.Word(form, pos)
            word.senses = [english_wiktionary.Sense(gloss, english_wiktionary.labels({"tags": tags.split()}), [])]
            self.new_entry(Entry(lemma=form, pos=pos, sources=SOURCE_WIKTIONARY), partial(self.word_rows, word=word))
        self.flush_entries()
        self.flush_rows()

    def report(self) -> Report:
        report = super().report()
        report.counts["quotations"] = Example.objects.using(self.database).exclude(ref="").count()
        return report


def build(sources: EnglishSources, *, say: Callable[[str], Any]) -> Report:
    builder = EnglishBuilder(say)
    with transaction.atomic(using=builder.database):
        builder.clear()
        say("English Wiktionary")
        builder.read_english(sources.english)
        say("Russian Wiktionary")
        builder.read_russian(sources.russian, ENGLISH.language)
        say("WikDict")
        builder.read_russian_wikdict(sources, ENGLISH.language)
        say("Russian meanings and search terms")
        builder.write_russian()
        builder.write_terms()
        say("frequency")
        builder.rank(sources.frequency, COUNTED_FORMS)
        return builder.report()
