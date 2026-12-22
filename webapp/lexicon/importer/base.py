"""What every dictionary's build shares: entries and their rows written in batches into the dictionary's own
database, meanings gathered from several sources and turned into search terms, and the frequency rank. Each
dictionary's steps are in its own module (`dutch.py`)."""

import re
from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path

from django.db import connections
from django.db.models import Model

from ..models import Entry, Example, Form, Gloss, Term
from ..normalize import key

BATCH = 2000
TERM_WORDS = 4  # a gloss piece longer than this is a definition, not a word to search by
TERM_LENGTH = 60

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
        self.form_keys: set[str] = set()  # every form's key so far
        self.by_lemma: defaultdict[str, list[int]] = defaultdict(list)
        self.by_key: defaultdict[str, list[int]] = defaultdict(list)
        self.articles: dict[int, str] = {}
        self.terms: dict[tuple[int, str, str], int] = {}  # (entry, lang, key) -> weight
        self.rows: defaultdict[type[Model], list[Model]] = defaultdict(list)
        self.pending: dict[tuple[str, str], tuple[Entry, list[Callable[[int], None]]]] = {}

    # ---- writing ----

    def add(self, row: Model) -> None:
        rows = self.rows[type(row)]
        rows.append(row)
        if len(rows) >= BATCH:
            self.flush_rows(type(row))

    def flush_rows(self, model: type[Model] | None = None) -> None:
        for kind in [model] if model else list(self.rows):
            rows = self.rows.pop(kind, [])
            if rows:
                kind._default_manager.using(self.database).bulk_create(
                    rows, batch_size=BATCH, ignore_conflicts=kind is Form
                )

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
            self.ids[entry.lemma, entry.pos] = entry.pk
            self.by_lemma[entry.lemma].append(entry.pk)
            self.by_key[entry.key].append(entry.pk)
            if entry.article:
                self.articles[entry.pk] = entry.article
            for then in callbacks:
                then(entry.pk)

    def update(self, column: str, values: Iterable[tuple[str, int]]) -> None:
        with connections[self.database].cursor() as cursor:
            cursor.executemany(f"UPDATE lexicon_entry SET {column} = %s WHERE id = %s", list(values))  # noqa: S608

    def add_form(self, entry_id: int, form: str, tags: str, source: str) -> None:
        self.add(Form(entry_id=entry_id, form=form, key=key(form), tags=tags, source=source))
        self.form_keys.add(key(form))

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

    def write_terms(self) -> None:
        self.flush_rows()
        for (pk, lang, word), weight in self.terms.items():
            self.add(Term(entry_id=pk, lang=lang, key=word, weight=weight))
        self.flush_rows()

    # ---- the whole database ----

    def clear(self) -> None:
        with connections[self.database].cursor() as cursor:
            for table in ("term", "example", "gloss", "form", "entry"):
                cursor.execute(f"DELETE FROM lexicon_{table}")  # noqa: S608

    def rank(self, path: Path) -> None:
        """Each entry's place on the frequency list: the best of its lemma's and its forms'."""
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
                "UPDATE lexicon_entry SET rank = (SELECT MIN(r) FROM ("
                " SELECT f.rank AS r FROM frequency f WHERE f.key = lexicon_entry.key"
                " UNION ALL SELECT f.rank FROM lexicon_form o JOIN frequency f ON f.key = o.key"
                " WHERE o.entry_id = lexicon_entry.id))"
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
        return report
