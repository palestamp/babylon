"""What every dictionary's build shares: entries and their rows written in batches into the dictionary's own
database, meanings gathered from several sources and turned into search terms, the Russian sources (the Russian
Wiktionary and WikDict), and the frequency rank. Each dictionary's steps are in its own module (`dutch.py`,
`english.py`)."""

import re
from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path

from django.db import connections, reset_queries
from django.db.models import Model

from ..models import Entry, Example, Form, Gloss, Language, Note, Term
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
        self.rows: defaultdict[type[Model], list[Model]] = defaultdict(list)
        self.pending: dict[tuple[str, str], tuple[Entry, list[Callable[[int], None]]]] = {}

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
        weak_from: int | None = None,
        enough: int = 0,
    ) -> list[str]:
        """An entry's meanings in one language from several sources, `(rank, text)`: best source first, each once, at
        most `cap`. Those ranked `weak_from` or worse only fill up to `enough`. Returns what was added."""
        shown: list[str] = []
        said: set[str] = set()  # each shown meaning, and each word in it ("товарищ; подмастерье")
        for rank, raw in sorted(candidates, key=lambda item: item[0]):
            text = " ".join(raw.split())
            if weak_from is not None and rank >= weak_from and len(shown) >= enough:
                break
            if text and key(text) not in said:
                shown.append(text)
                said |= {key(text), *term_keys(text)}
        for position, text in enumerate(shown[:cap]):
            self.add(Gloss(entry_id=pk, lang=lang, text=text, position=position, source=source))
        return shown[:cap]

    # ---- the Russian sources, for any dictionary's language ----

    def read_russian(self, path: Path, language: str) -> None:
        """The Russian Wiktionary: the words of `language` it defines, and Russian words translated into it."""
        for item in wiktionary.read_russian(path, language):
            if isinstance(item, wiktionary.RussianDefined):
                for pk in self.resolve(item.lemma, item.pos):
                    self.russian[pk] += [(RU_DEFINED, strip_stress(g)) for g in item.glosses]
            else:
                word = strip_stress(item.word)
                for translated in item.words:
                    for pk in self.resolve(translated, item.pos):
                        self.russian[pk].append((RU_TRANSLATED, word))
                        self.add_term(pk, Language.RUSSIAN, key(word), 3)

    def read_russian_wikdict(self, sources: Sources, language: str) -> None:
        """WikDict's pairs between `language` and Russian, both ways."""
        for pair in wikdict.read(sources.wikdict(f"{language}-ru")):
            for pk in self.resolve(pair.word, pair.pos):
                rank = RU_WIKDICT if pair.good else RU_WIKDICT_INFERRED
                self.russian[pk] += [(rank, text) for text in pair.translations]
        for pair in wikdict.read(sources.wikdict(f"ru-{language}")):
            for translated in pair.translations:
                for pk in self.resolve(translated, pair.pos):
                    self.russian[pk].append((RU_TRANSLATED if pair.good else RU_WIKDICT_INFERRED, pair.word))
                    self.add_term(pk, Language.RUSSIAN, key(pair.word), 3 if pair.good else 2)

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
                weak_from=RU_TRANSLATED,
                enough=WEAK_AFTER,
            )
            for text in shown:
                for index, word in enumerate(term_keys(text)):
                    self.add_term(pk, Language.RUSSIAN, word, 2 if index == 0 else 1)

    def write_terms(self) -> None:
        self.flush_rows()
        for (pk, lang, word), weight in self.terms.items():
            self.add(Term(entry_id=pk, lang=lang, key=word, weight=weight))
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
        return report
