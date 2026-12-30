"""What every dictionary's build shares: entries and their rows written in batches into the dictionary's own
database, meanings gathered from several sources and turned into search terms, the Russian sources (the Russian
Wiktionary and WikDict), and the frequency rank. Each dictionary's steps are in its own module (`dutch.py`,
`english.py`)."""

import re
import sqlite3
import zlib
from collections import defaultdict
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

from django.db import DatabaseError, connections, reset_queries
from django.db.models import Model, Q

from ..models import UNSURE, Entry, Evidence, Example, Form, Gloss, Language, Note, Term
from ..normalize import key, strip_stress
from . import wikdict, wiktionary
from .download import Sources

BATCH = 2000
TERM_WORDS = 4  # a gloss piece longer than this is a definition, not a word to search by
TERM_LENGTH = 60

SOURCE_WIKTIONARY = "wiktionary"
SOURCE_RUSSIAN = "wiktionary-ru"

RUSSIAN_GLOSSES = 8
WEAK_AFTER = 3  # Russian meanings from weak sources are added only to fewer than this many
# Where a Russian meaning comes from, best first (lower is shown first): the dictionary's own translation tables, the
# Russian Wiktionary's definitions, another edition's tables, WikDict, a Russian word translated back, WikDict's guesses
RU_OWN, RU_DEFINED, RU_OTHER_TABLE, RU_WIKDICT, RU_TRANSLATED, RU_WIKDICT_INFERRED = range(6)
RU_EVIDENCE = dict.fromkeys(range(RU_TRANSLATED), Evidence.DIRECT) | {
    RU_TRANSLATED: Evidence.REVERSE,
    RU_WIKDICT_INFERRED: Evidence.INFERRED,
}
TERM_UNSURE = 0  # the weight of a word found by a reverse or inferred translation: below every direct one
TERM_BOTH_WAYS = 3  # of one direct and given back too: идти finds gaan before sneeuwen

SHRINK = 0.9  # a build with fewer than this much of what the last one had is refused unless said to be meant


class ImportRejected(Exception):
    """The build is not what a dictionary should be: nothing of it is kept."""


_BRACKETS = re.compile(r"\([^)]*\)")
_LEADING = re.compile(r"^(to|a|an|the) ", re.IGNORECASE)


def term_keys(gloss: str) -> list[str]:
    """The words a gloss can be found by: `to run, go fast (on foot)` → `run`, `go fast`."""
    keys = []
    for piece in re.split(r"[;,]", _BRACKETS.sub("", gloss)):
        word = key(_LEADING.sub("", piece.strip()))
        if word and len(word.split()) <= TERM_WORDS and len(word) <= TERM_LENGTH and word not in keys:
            keys.append(word)
    return keys


@dataclass
class Report:
    counts: dict[str, int] = field(default_factory=dict)

    def __str__(self) -> str:
        return ", ".join(f"{count} {name}" for name, count in self.counts.items())


class Builder:
    def __init__(self, database: str, say: Callable[[str], None]) -> None:
        self.database = database
        self.say = say
        self.ids: dict[tuple[str, str], int] = {}  # (lemma, pos) -> entry id
        self.by_lemma: defaultdict[str, list[int]] = defaultdict(list)
        self.by_key: defaultdict[str, list[int]] = defaultdict(list)
        self.russian: defaultdict[int, list[tuple[int, str]]] = defaultdict(list)  # entry -> (rank, meaning)
        self.terms: dict[tuple[int, str, str], int] = {}  # (entry, lang, key) -> weight
        self.given_back: set[tuple[int, str, str]] = set()  # the terms a source gives the entry's word for
        self.rows: defaultdict[type[Model], list[Model]] = defaultdict(list)
        self.pending: dict[tuple[str, str], tuple[Entry, list[Callable[[int], None]]]] = {}
        self.accepted: dict[str, int] = {}  # rows taken from each source that must have some

    # ---- is it a dictionary? ----

    def expect(self, *sources: str) -> None:
        """Name the sources a build is worthless without."""
        for source in sources:
            self.accepted[source] = 0

    def accept(self, source: str, rows: int = 1) -> None:
        self.accepted[source] = self.accepted.get(source, 0) + rows

    @contextmanager
    def reading(self, *paths: Path) -> Iterator[None]:
        """Say which file it was, when one can't be read."""
        try:
            yield
        except (OSError, EOFError, ValueError, zlib.error, sqlite3.Error, DatabaseError) as error:
            names = ", ".join(path.name for path in paths)
            raise ImportRejected(
                f"{names} can't be read ({error}). Delete the broken file and run the import again."
            ) from error

    def coverage(self) -> dict[str, int]:
        """How much of the dictionary each source gave, as far as the rows tell: what a new build is held against."""
        entries = Entry.objects.using(self.database)
        first = Q(sources=SOURCE_WIKTIONARY) | Q(sources__startswith=f"{SOURCE_WIKTIONARY},")
        glosses = Gloss.objects.using(self.database)
        return {
            "Wiktionary entries": entries.filter(first).count(),
            "Wiktionary meanings": glosses.filter(source=SOURCE_WIKTIONARY).count(),
            "Wiktionary forms": Form.objects.using(self.database).filter(source=SOURCE_WIKTIONARY).count(),
            "Russian meanings": glosses.filter(lang=Language.RUSSIAN).count(),
        }

    def verify(self, before: dict[str, int], *, allow_shrink: bool) -> None:
        """Raise `ImportRejected` for a build with a source missing from it, or far smaller than the one `before`."""
        after = self.coverage()
        empty = [name for name, rows in self.accepted.items() if not rows]
        empty += [name for name in ("Wiktionary entries", "Wiktionary forms") if not after[name]]
        if empty:
            raise ImportRejected(f"nothing was read for: {', '.join(empty)}")
        shrunk = [f"{name} {old} → {after[name]}" for name, old in before.items() if after[name] < old * SHRINK]
        if shrunk and not allow_shrink:
            raise ImportRejected(
                f"much smaller than the dictionary there now: {', '.join(shrunk)}. "
                "If that is meant, run again with --allow-shrink."
            )

    # ---- writing ----

    def add(self, row: Model) -> None:
        row._state.db = self.database  # a row pointing at it (a quotation at its meaning) must name the same one
        rows = self.rows[type(row)]
        rows.append(row)
        if len(rows) >= BATCH:
            self.flush_rows(type(row))

    def flush_rows(self, model: type[Model] | None = None) -> None:
        if model is Example:  # quotations point at meanings and notes, which need their ids first
            self.flush_rows(Gloss)
            self.flush_rows(Note)
        for kind in [model] if model else sorted(self.rows, key=lambda kind: kind is Example):
            rows = self.rows.pop(kind, [])
            if rows:
                kind._default_manager.using(self.database).bulk_create(
                    rows, batch_size=BATCH, ignore_conflicts=kind is Form
                )
        reset_queries()  # with DEBUG on Django keeps every query it ran, rows and all

    def new_entry(self, entry: Entry, then: Callable[[int], None] | None = None) -> None:
        """Queue an entry; `then(id)` adds its rows once it has an id (also for a second source of the same word)."""
        slot = (entry.lemma, entry.pos)
        if slot in self.ids:
            if then:
                then(self.ids[slot])
            return
        if slot in self.pending:
            if then:
                self.pending[slot][1].append(then)
            return
        entry.key = key(entry.lemma)
        self.pending[slot] = (entry, [then] if then else [])
        if len(self.pending) >= BATCH:
            self.flush_entries()

    def flush_entries(self) -> None:
        pending, self.pending = self.pending, {}
        Entry.objects.using(self.database).bulk_create([entry for entry, _ in pending.values()], batch_size=BATCH)
        for entry, callbacks in pending.values():
            assert entry.pk is not None
            self.remember(entry)
            for then in callbacks:
                then(entry.pk)
        reset_queries()

    def remember(self, entry: Entry) -> None:
        """Keep the maps later sources find an entry by."""
        assert entry.pk is not None
        self.ids[entry.lemma, entry.pos] = entry.pk
        self.by_lemma[entry.lemma].append(entry.pk)
        self.by_key[entry.key].append(entry.pk)

    def update(self, column: str, values: Iterable[tuple[str, int]]) -> None:
        with connections[self.database].cursor() as cursor:
            cursor.executemany(f"UPDATE lexicon_entry SET {column} = %s WHERE id = %s", list(values))  # noqa: S608

    def add_form(self, entry_id: int, form: str, tags: str, source: str) -> None:
        self.add(Form(entry_id=entry_id, form=form, key=key(form), tags=tags, source=source))

    def add_term(self, entry_id: int, lang: str, word: str, weight: int) -> None:
        if word and len(word) <= TERM_LENGTH:
            slot = (entry_id, lang, word)
            self.terms[slot] = max(weight, self.terms.get(slot, 0))

    def add_reverse_term(self, entry_id: int, lang: str, word: str, *, good: bool = True) -> None:
        """A word a source translates by the entry's: not trusted alone, but `good` it backs a direct translation."""
        self.add_term(entry_id, lang, word, TERM_UNSURE)
        if good:
            self.given_back.add((entry_id, lang, word))

    def resolve(self, lemma: str, pos: str | None) -> list[int]:
        """The entries a source's word means: the same part of speech if there is one, else every entry of it."""
        if pos and (lemma, pos) in self.ids:
            return [self.ids[lemma, pos]]
        return self.by_lemma.get(lemma) or self.by_key.get(key(lemma), [])

    def add_ranked_glosses(
        self,
        pk: int,
        lang: str,
        candidates: list[tuple[int, str]],
        *,
        cap: int,
        source: str,
        evidence: dict[int, Evidence],
        weak_from: int | None = None,
        enough: int = 0,
    ) -> list[tuple[str, Evidence]]:
        """An entry's meanings in one language from several sources, `(rank, text)`: best source first, each once, at
        most `cap`. Those ranked `weak_from` or worse only fill up to `enough`. A meaning several sources give keeps the
        best's `evidence` (by rank). Returns what was added, with its evidence."""
        shown: list[tuple[str, Evidence]] = []
        said: set[str] = set()  # each shown meaning, and each word in it ("товарищ; подмастерье")
        for rank, raw in sorted(candidates, key=lambda item: item[0]):
            text = " ".join(raw.split())
            if weak_from is not None and rank >= weak_from and len(shown) >= enough:
                break
            if text and key(text) not in said:
                shown.append((text, evidence[rank]))
                said |= {key(text), *term_keys(text)}
        for position, (text, how) in enumerate(shown[:cap]):
            self.add(Gloss(entry_id=pk, lang=lang, text=text, position=position, source=source, evidence=how))
        return shown[:cap]

    # ---- the Russian sources, for any dictionary's language ----

    def read_russian(self, path: Path, language: str) -> None:
        """The Russian Wiktionary: the words of `language` it defines, and Russian words translated into it."""
        for item in wiktionary.read_russian(path, language):
            self.accept("the Russian Wiktionary")
            if isinstance(item, wiktionary.RussianDefined):
                for pk in self.resolve(item.lemma, item.pos):
                    self.russian[pk] += [(RU_DEFINED, strip_stress(g)) for g in item.glosses]
            else:
                word = strip_stress(item.word)
                for translated in item.words:
                    for pk in self.resolve(translated, item.pos):
                        self.russian[pk].append((RU_TRANSLATED, word))
                        self.add_reverse_term(pk, Language.RUSSIAN, key(word))

    def read_russian_wikdict(self, sources: Sources, language: str) -> None:
        """WikDict's pairs between `language` and Russian, both ways."""
        for pair in wikdict.read(sources.wikdict(f"{language}-ru")):
            self.accept(f"WikDict {language}-ru")
            for pk in self.resolve(pair.word, pair.pos):
                rank = RU_WIKDICT if pair.good else RU_WIKDICT_INFERRED
                self.russian[pk] += [(rank, text) for text in pair.translations]
        for pair in wikdict.read(sources.wikdict(f"ru-{language}")):
            self.accept(f"WikDict ru-{language}")
            for translated in pair.translations:
                for pk in self.resolve(translated, pair.pos):
                    self.russian[pk].append((RU_TRANSLATED if pair.good else RU_WIKDICT_INFERRED, pair.word))
                    self.add_reverse_term(pk, Language.RUSSIAN, key(pair.word), good=pair.good)

    def write_russian(self) -> None:
        """The Russian meanings gathered so far, and the Russian words that find an entry by them."""
        for pk, candidates in self.russian.items():
            # reverse lookups and inferred pairs only fill a gap: `pad` is not "походить"
            shown = self.add_ranked_glosses(
                pk,
                Language.RUSSIAN,
                candidates,
                cap=RUSSIAN_GLOSSES,
                source=SOURCE_RUSSIAN,
                evidence=RU_EVIDENCE,
                weak_from=RU_TRANSLATED,
                enough=WEAK_AFTER,
            )
            for text, how in shown:
                for index, word in enumerate(term_keys(text)):
                    weight = TERM_UNSURE if how in UNSURE else 2 if index == 0 else 1
                    self.add_term(pk, Language.RUSSIAN, word, weight)

    def write_terms(self) -> None:
        self.flush_rows()
        for (pk, lang, word), weight in self.terms.items():
            both = weight > TERM_UNSURE and (pk, lang, word) in self.given_back
            self.add(Term(entry_id=pk, lang=lang, key=word, weight=TERM_BOTH_WAYS if both else weight))
        self.flush_rows()

    # ---- the whole database ----

    def clear(self) -> None:
        with connections[self.database].cursor() as cursor:
            for table in ("term", "example", "note", "gloss", "form", "entry"):
                cursor.execute(f"DELETE FROM lexicon_{table}")  # noqa: S608

    def index_examples(self) -> None:
        """Rebuild the full-text index of the example texts (`services/quotations.py` searches it)."""
        self.flush_rows()
        with connections[self.database].cursor() as cursor:
            cursor.execute("INSERT INTO lexicon_example_fts(lexicon_example_fts) VALUES ('rebuild')")

    def rank(self, path: Path, forms: str = "1") -> None:
        """Each entry's place on the frequency list: the best of its lemma's and its forms' (`forms`: an SQL condition
        on the form `o`, for which of them count)."""
        ranks: dict[str, int] = {}
        with path.open(encoding="utf-8") as f:
            for position, line in enumerate(f, start=1):
                word = key(line.split(" ", 1)[0])
                if word:
                    ranks.setdefault(word, position)
        self.accept("the frequency list", len(ranks))
        with connections[self.database].cursor() as cursor:
            cursor.execute("CREATE TEMP TABLE frequency (key TEXT PRIMARY KEY, rank INTEGER)")
            cursor.executemany("INSERT INTO frequency VALUES (%s, %s)", list(ranks.items()))
            cursor.execute(
                "UPDATE lexicon_entry SET rank = (SELECT MIN(r) FROM ("  # noqa: S608 (`forms` is the builder's own)
                " SELECT f.rank AS r FROM frequency f WHERE f.key = lexicon_entry.key"
                " UNION ALL SELECT f.rank FROM lexicon_form o JOIN frequency f ON f.key = o.key"
                f" WHERE o.entry_id = lexicon_entry.id AND {forms}))"
            )
            cursor.execute("DROP TABLE frequency")

    def only_unsure(self, lang: str) -> int:
        """How many entries have translations in `lang`, none of them trusted."""
        entries = Gloss.objects.using(self.database).filter(lang=lang).order_by().values("entry")
        return entries.distinct().count() - entries.exclude(evidence__in=UNSURE).distinct().count()

    def report(self) -> Report:
        report = Report()
        for model, name in (
            (Entry, "entries"),
            (Gloss, "meanings"),
            (Form, "forms"),
            (Example, "examples"),
            (Term, "terms"),
        ):
            report.counts[name] = model._default_manager.using(self.database).count()
        report.counts["entries in Russian"] = (
            Entry.objects.using(self.database).filter(glosses__lang=Language.RUSSIAN).distinct().count()
        )
        report.counts["entries with only unsure Russian"] = self.only_unsure(Language.RUSSIAN)
        return report
