"""Building the English dictionary's database from the downloaded sources, in one transaction.

1. English Wiktionary (its English entries, `english_wiktionary.py`): every word but bare surnames, given names and
   places, with its meanings, their register labels and quotations, pronunciation, etymology, synonyms, inflections and
   Russian translations. Inflections and other spellings that have no meaning of their own (`o'er`, `fightin'`) become
   forms of their word.
2. Webster's 1913 (`gcide.py`): its meanings, synonym lines and notes on usage, beside Wiktionary's; a word or part of
   speech that only Webster has gets an entry.
3. Russian Wiktionary and WikDict: more Russian meanings, and the Russian words that find an entry.
4. The frequency list: each entry's rank, by its lemma or any of its inflections.

It is large (some 700,000 entries), so nothing is kept per entry in memory: the spellings wait in a temporary table
for their words, and the Russian sources find entries with queries."""

from collections import defaultdict
from collections.abc import Callable
from functools import lru_cache, partial
from pathlib import Path
from typing import Any

from django.db import connections, transaction

from ..dictionaries import ENGLISH
from ..models import Entry, Example, Form, Gloss, Language, Note, NoteKind
from ..normalize import key
from . import english_wiktionary, gcide
from .base import BATCH, RU_OWN, SOURCE_WIKTIONARY, Builder, Report
from .download import KAIKKI, RUSSIAN_WIKTIONARY, Sources

GCIDE = "https://ftp.gnu.org/gnu/gcide/gcide-0.54.tar.xz"
SOURCE_WEBSTER = "webster"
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
    def webster(self) -> Path:
        return self.folder / "gcide.tar.xz"

    @property
    def frequency(self) -> Path:
        return self.folder / "frequency-en.txt"

    def files(self) -> list[tuple[str, Path]]:
        # kaikki.org marks its per-language files as deprecated: the successor is the full raw dump, filtered on
        # `lang_code` "en" (which `english_wiktionary.read` already does)
        return [
            (f"{KAIKKI}/English/kaikki.org-dictionary-English.jsonl.gz", self.english),
            (RUSSIAN_WIKTIONARY, self.russian),
            (GCIDE, self.webster),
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
            # the lowercase word first: `saw` before `SAW`
            sql = f"SELECT id, pos FROM lexicon_entry WHERE {column} = %s ORDER BY lemma != lower(lemma), id"  # noqa: S608
            cursor.execute(sql, [value])
            return tuple(cursor.fetchall())

    # ---- the English Wiktionary ----

    def read_english(self, path: Path) -> None:
        with connections[self.database].cursor() as cursor:
            cursor.execute(
                "CREATE TEMP TABLE spelling"
                " (form TEXT, key TEXT, pos TEXT, lemma TEXT, lemma_key TEXT, tags TEXT, gloss TEXT)"
            )
        for words, spellings in english_wiktionary.read(path):
            self.accept("the English Wiktionary", len(words) + len(spellings))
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

    # ---- Webster's 1913 ----

    def read_webster(self, path: Path) -> None:
        missing: defaultdict[tuple[str, str], list[gcide.Entry]] = defaultdict(list)  # words only Webster has
        usages: list[tuple[str, str, gcide.Usage]] = []  # (headword, part of speech, note), for when all words are in
        for item in gcide.read(path):
            self.accept("Webster's 1913")
            if item.pos is None:
                continue
            usages += [(item.words[0], item.pos, usage) for usage in item.usages]
            pk = next((pk for word in item.words for pk in self.same_word(word, item.pos)), None)
            if pk is not None:
                self.webster_notes(pk, item)
            elif item.senses:
                missing[item.words[0].lower(), item.pos].append(item)  # Webster capitalises every headword
        for (lemma, pos), items in missing.items():
            entry = Entry(lemma=lemma, pos=pos, sources=SOURCE_WEBSTER)
            self.new_entry(entry, partial(self.webster_meanings, items=items))
        self.flush_entries()
        self._entries.cache_clear()  # it remembers these words as missing
        self.webster_usages(usages)
        self.flush_rows()

    def same_word(self, word: str, pos: str) -> list[int]:
        return [pk for pk, part in self._entries("key", key(word)) if part == pos]

    def webster_notes(self, pk: int, item: gcide.Entry) -> None:
        for sense in item.senses:
            note = self.webster_note(pk, NoteKind.SENSE, sense.text, sense.label)
            self.webster_quotes(pk, sense, note=note)
        for line in item.synonyms:
            self.webster_note(pk, NoteKind.SYNONYMS, line)

    def webster_meanings(self, pk: int, items: list[gcide.Entry]) -> None:
        """A word only Webster has: its meanings are the entry's own."""
        senses = [*item.senses for item in items]
        for position, sense in enumerate(senses):
            gloss = Gloss(
                entry_id=pk,
                lang=Language.ENGLISH,
                text=sense.text,
                labels=sense.label[:200],
                position=position,
                source=SOURCE_WEBSTER,
            )
            self.add(gloss)
            self.webster_quotes(pk, sense, gloss=gloss)
        for line in [*item.synonyms for item in items]:
            self.webster_note(pk, NoteKind.SYNONYMS, line)

    def webster_note(self, pk: int, kind: NoteKind, text: str, labels: str = "") -> Note:
        note = Note(entry_id=pk, kind=kind, text=text, labels=labels[:200], source=SOURCE_WEBSTER)
        self.add(note)
        return note

    def webster_quotes(
        self, pk: int, sense: gcide.Sense, *, note: Note | None = None, gloss: Gloss | None = None
    ) -> None:
        for position, (text, author) in enumerate(sense.quotes):
            self.add(Example(entry_id=pk, note=note, gloss=gloss, text=text, ref=author, position=position))

    def webster_usages(self, usages: list[tuple[str, str, gcide.Usage]]) -> None:
        """A note that tells words apart goes on each of them."""
        added: set[tuple[int, str]] = set()
        for head, pos, usage in usages:
            for word in (head, *usage.words):
                found = self.same_word(word, pos) or [pk for pk, _ in self._entries("key", key(word))]
                if found and (found[0], usage.text) not in added:
                    added.add((found[0], usage.text))
                    self.webster_note(found[0], NoteKind.USAGE, usage.text)

    def coverage(self) -> dict[str, int]:
        notes = Note.objects.using(self.database).filter(source=SOURCE_WEBSTER)
        return super().coverage() | {"Webster's notes": notes.count()}

    def report(self) -> Report:
        report = super().report()
        report.counts["Webster notes"] = Note.objects.using(self.database).count()
        report.counts["quotations"] = Example.objects.using(self.database).exclude(ref="").count()
        return report


def build(sources: EnglishSources, *, say: Callable[[str], Any], allow_shrink: bool = False) -> Report:
    builder = EnglishBuilder(say)
    with transaction.atomic(using=builder.database):
        before = builder.coverage()
        pairs = [sources.wikdict(pair) for pair in sources.wikdict_pairs]
        builder.expect("the English Wiktionary", "Webster's 1913", "the Russian Wiktionary", "the frequency list")
        builder.expect(*(f"WikDict {pair}" for pair in sources.wikdict_pairs))
        builder.clear()
        say("English Wiktionary")
        with builder.reading(sources.english):
            builder.read_english(sources.english)
        say("Webster's 1913")
        with builder.reading(sources.webster):
            builder.read_webster(sources.webster)
        say("Russian Wiktionary")
        with builder.reading(sources.russian):
            builder.read_russian(sources.russian, ENGLISH.language)
        say("WikDict")
        with builder.reading(*pairs):
            builder.read_russian_wikdict(sources, ENGLISH.language)
        say("Russian meanings and search terms")
        builder.write_russian()
        builder.write_terms()
        say("frequency")
        with builder.reading(sources.frequency):
            builder.rank(sources.frequency, COUNTED_FORMS)
        say("quotation index")
        builder.index_examples()
        builder.verify(before, allow_shrink=allow_shrink)
        return builder.report()
