"""Building the dictionary database from the downloaded sources, in one transaction: pages keep reading the old words
until it commits, and since the words have a database of their own, the main one is never locked meanwhile.

The order matters, each source filling what the ones before left out:
1. English Wiktionary (Dutch entries): the entries, English meanings, article, plural, diminutive, conjugation,
   examples; inflected forms with entries of their own are attached to their lemma.
2. GiGaNT-Molex, when given: its article wins (hand-checked), its forms join their entries, and a noun Wiktionary
   lacks becomes an entry (for its article: compounds); not other parts of speech, nor a lemma that is already some
   word's form (Molex has `heb` and `ik` as nouns), all capitals or one letter: without a meaning they are noise.
3. Dutch Wiktionary: the perfect auxiliary, the article where still missing, more entries (compounds), English and
   Russian translations, the conjugation of verbs the English edition has no table for.
4. Russian Wiktionary and WikDict: the Russian meanings (best source first, at most `RUSSIAN_GLOSSES`), the English
   ones of entries that still have none, and the English and Russian words that find an entry (`Term`).
5. The frequency list: each entry's rank, by its lemma or any of its forms.
"""

import re
from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import Any

from django.db import connections, transaction
from django.db.models import Model

from ..models import Entry, Example, Form, Gloss, Language, Term
from ..normalize import key, strip_stress
from ..routers import DATABASE
from . import molex, wikdict, wiktionary
from .download import Sources

SOURCE_WIKTIONARY = "wiktionary"
SOURCE_DUTCH = "wiktionary-nl"
SOURCE_RUSSIAN = "wiktionary-ru"
SOURCE_MOLEX = "molex"
SOURCE_WIKDICT = "wikdict"
BATCH = 2000
RUSSIAN_GLOSSES = 8
ENGLISH_GLOSSES = 6
WEAK_AFTER = 3  # Russian meanings from weak sources are added only to fewer than this many
TERM_WORDS = 4  # a gloss piece longer than this is a definition, not a word to search by
TERM_LENGTH = 60

# Where a Russian meaning comes from, best first (lower is shown first)
RU_DEFINED, RU_DUTCH_TABLE, RU_WIKDICT, RU_TRANSLATED, RU_WIKDICT_INFERRED = range(1, 6)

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
    def __init__(self, say: Callable[[str], None]) -> None:
        self.say = say
        self.ids: dict[tuple[str, str], int] = {}  # (lemma, pos) -> entry id
        self.form_keys: set[str] = set()  # every form's key so far
        self.by_lemma: defaultdict[str, list[int]] = defaultdict(list)
        self.by_key: defaultdict[str, list[int]] = defaultdict(list)
        self.articles: dict[int, str] = {}
        self.english: set[int] = set()  # entries with an English meaning from the English Wiktionary
        self.conjugated: set[int] = set()
        self.russian: defaultdict[int, list[tuple[int, str]]] = defaultdict(list)
        self.english_extra: defaultdict[int, list[tuple[int, str]]] = defaultdict(list)
        self.terms: dict[tuple[int, str, str], int] = {}  # (entry, lang, key) -> weight
        self.english_articles: defaultdict[int, set[str]] = defaultdict(set)  # several etymologies: het pad, de pad
        self.positions: defaultdict[int, int] = defaultdict(int)  # English meanings so far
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
                kind._default_manager.using(DATABASE).bulk_create(rows, batch_size=BATCH, ignore_conflicts=kind is Form)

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
        Entry.objects.using(DATABASE).bulk_create([entry for entry, _ in pending.values()], batch_size=BATCH)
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
        with connections[DATABASE].cursor() as cursor:
            cursor.executemany(f"UPDATE dictionary_entry SET {column} = %s WHERE id = %s", list(values))  # noqa: S608

    def add_form(self, entry_id: int, form: str, tags: str, source: str) -> None:
        self.add(Form(entry_id=entry_id, form=form, key=key(form), tags=tags, source=source))
        self.form_keys.add(key(form))

    def add_term(self, entry_id: int, lang: str, word: str, weight: int) -> None:
        if word and len(word) <= TERM_LENGTH:
            slot = (entry_id, lang, word)
            self.terms[slot] = max(weight, self.terms.get(slot, 0))

    def resolve(self, lemma: str, pos: str | None) -> list[int]:
        """The entries a source's Dutch word means: the same part of speech if there is one, else every entry of it."""
        if pos and (lemma, pos) in self.ids:
            return [self.ids[lemma, pos]]
        return self.by_lemma.get(lemma) or self.by_key.get(key(lemma), [])

    # ---- the sources ----

    def clear(self) -> None:
        with connections[DATABASE].cursor() as cursor:
            for table in ("term", "example", "gloss", "form", "entry"):
                cursor.execute(f"DELETE FROM dictionary_{table}")  # noqa: S608

    def read_english(self, path: Path) -> None:
        forms_of: list[wiktionary.FormOf] = []
        for item in wiktionary.read_english(path):
            if isinstance(item, wiktionary.FormOf):
                forms_of.append(item)
                continue
            entry = Entry(
                lemma=item.lemma,
                pos=item.pos,
                article=item.article,
                plural=item.plural,
                diminutive=item.diminutive,
                verb_class=item.verb_class,
                sources=SOURCE_WIKTIONARY,
            )
            self.new_entry(entry, partial(self.english_rows, item=item))
        self.flush_entries()
        both = [pk for pk, found in self.english_articles.items() if {"de", "het"} <= found]
        self.update("article", [("de/het", pk) for pk in both])
        self.articles.update(dict.fromkeys(both, "de/het"))
        for item in forms_of:
            target = self.resolve(item.lemma, item.pos)
            if target:
                self.add_form(target[0], item.form, item.tags, SOURCE_WIKTIONARY)
        self.flush_rows()

    def english_rows(self, pk: int, item: wiktionary.EnglishEntry) -> None:
        if item.article:
            self.english_articles[pk].update(item.article.split("/"))
        for text in item.glosses:
            position = self.positions[pk]
            self.positions[pk] += 1
            self.add(Gloss(entry_id=pk, lang=Language.ENGLISH, text=text, position=position, source=SOURCE_WIKTIONARY))
            for index, word in enumerate(term_keys(text)):
                self.add_term(pk, Language.ENGLISH, word, 3 if position == 0 and index == 0 else 2 if index == 0 else 1)
        if item.glosses:
            self.english.add(pk)
        for position, (text, translation) in enumerate(item.examples):
            self.add(Example(entry_id=pk, text=text, translation=translation, position=position))
        for form, tags in item.forms:
            self.add_form(pk, form, tags, SOURCE_WIKTIONARY)
        if item.conjugated:
            self.conjugated.add(pk)

    def read_molex(self, path: Path) -> None:
        articles: list[tuple[str, int]] = []
        tagged: list[tuple[str, int]] = []
        for lemma in molex.read(path):
            pk = self.ids.get((lemma.lemma, lemma.pos))
            if pk is None:
                if not self.molex_only(lemma):
                    continue
                entry = Entry(lemma=lemma.lemma, pos=lemma.pos, article=lemma.article, sources=SOURCE_MOLEX)
                self.new_entry(entry, partial(self.molex_forms, lemma=lemma))
                continue
            if lemma.article and self.articles.get(pk) != lemma.article:
                articles.append((lemma.article, pk))
                self.articles[pk] = lemma.article
            tagged.append((f",{SOURCE_MOLEX}", pk))
            self.molex_forms(pk, lemma)
        self.flush_entries()
        self.update("article", articles)
        with connections[DATABASE].cursor() as cursor:
            cursor.executemany("UPDATE dictionary_entry SET sources = sources || %s WHERE id = %s", tagged)
        self.flush_rows()

    def molex_only(self, lemma: molex.MolexLemma) -> bool:
        """Whether a lemma Wiktionary lacks is worth an entry of its own: a noun with an article, not a known word."""
        word = key(lemma.lemma)
        return (
            lemma.pos == "noun"
            and bool(lemma.article)
            and len(lemma.lemma) > 1
            and not lemma.lemma.isupper()
            and word not in self.by_key
            and word not in self.form_keys
        )

    def molex_forms(self, pk: int, lemma: molex.MolexLemma) -> None:
        for form, tag in lemma.forms.items():
            self.add_form(pk, form, tag, SOURCE_MOLEX)

    def read_dutch(self, path: Path) -> None:
        auxiliaries: list[tuple[str, int]] = []
        articles: list[tuple[str, int]] = []
        for item in wiktionary.read_dutch(path):
            pk = self.ids.get((item.lemma, item.pos))
            if pk is None:
                if (item.pos == "noun" and item.article) or item.english or item.russian:
                    entry = Entry(
                        lemma=item.lemma,
                        pos=item.pos,
                        article=item.article,
                        auxiliary="/".join(sorted(item.auxiliaries)),
                        sources=SOURCE_DUTCH,
                    )
                    self.new_entry(entry, partial(self.dutch_rows, item=item))
                continue
            if item.auxiliaries:
                auxiliaries.append(("/".join(sorted(item.auxiliaries)), pk))
            if item.article and not self.articles.get(pk):
                articles.append((item.article, pk))
                self.articles[pk] = item.article
            self.dutch_rows(pk, item)
        self.flush_entries()
        if ("hebben", "verb") in self.ids:  # its page lists no perfect of its own: the auxiliary takes itself
            auxiliaries.append(("hebben", self.ids["hebben", "verb"]))
        self.update("auxiliary", auxiliaries)
        self.update("article", articles)
        self.flush_rows()

    def dutch_rows(self, pk: int, item: wiktionary.DutchEntry) -> None:
        for text in item.english:
            self.english_extra[pk].append((1, text))
            self.add_term(pk, Language.ENGLISH, key(text), 3)
        for text in item.russian:
            self.russian[pk].append((RU_DUTCH_TABLE, strip_stress(text)))
        if item.pos == "verb" and pk not in self.conjugated and item.forms:
            for form, tags in item.forms:
                self.add_form(pk, form, tags, SOURCE_DUTCH)
            self.conjugated.add(pk)

    def read_russian(self, path: Path) -> None:
        for item in wiktionary.read_russian(path):
            if isinstance(item, wiktionary.RussianDefined):
                for pk in self.resolve(item.lemma, item.pos):
                    self.russian[pk] += [(RU_DEFINED, strip_stress(g)) for g in item.glosses]
            else:
                word = strip_stress(item.word)
                for dutch in item.dutch:
                    for pk in self.resolve(dutch, item.pos):
                        self.russian[pk].append((RU_TRANSLATED, word))
                        self.add_term(pk, Language.RUSSIAN, key(word), 3)

    def read_wikdict(self, sources: Sources) -> None:
        for pair in wikdict.read(sources.wikdict("nl-ru")):
            for pk in self.resolve(pair.word, pair.pos):
                rank = RU_WIKDICT if pair.good else RU_WIKDICT_INFERRED
                self.russian[pk] += [(rank, text) for text in pair.translations]
        for pair in wikdict.read(sources.wikdict("ru-nl")):
            for dutch in pair.translations:
                for pk in self.resolve(dutch, pair.pos):
                    self.russian[pk].append((RU_TRANSLATED if pair.good else RU_WIKDICT_INFERRED, pair.word))
                    self.add_term(pk, Language.RUSSIAN, key(pair.word), 3 if pair.good else 2)
        for pair in wikdict.read(sources.wikdict("nl-en")):
            for pk in self.resolve(pair.word, pair.pos):
                self.english_extra[pk] += [(2 if pair.good else 3, text) for text in pair.translations]
        for pair in wikdict.read(sources.wikdict("en-nl")):
            for dutch in pair.translations:
                for pk in self.resolve(dutch, pair.pos):
                    self.add_term(pk, Language.ENGLISH, key(pair.word), 3 if pair.good else 2)

    def write_glosses(self) -> None:
        """The Russian meanings, and the English ones of entries the English Wiktionary gave none: best source first,
        each once."""
        for lang, candidates, cap, source in (
            (Language.RUSSIAN, self.russian, RUSSIAN_GLOSSES, SOURCE_RUSSIAN),
            (Language.ENGLISH, self.english_extra, ENGLISH_GLOSSES, SOURCE_DUTCH),
        ):
            for pk, items in candidates.items():
                if lang == Language.ENGLISH and pk in self.english:
                    continue
                shown: list[str] = []
                said: set[str] = set()  # each shown meaning, and each word in it ("товарищ; подмастерье")
                for rank, raw in sorted(items, key=lambda item: item[0]):
                    text = " ".join(raw.split())
                    if lang == Language.RUSSIAN and rank >= RU_TRANSLATED and len(shown) >= WEAK_AFTER:
                        break  # reverse lookups and inferred pairs only fill a gap: `pad` is not "походить"
                    if text and key(text) not in said:
                        shown.append(text)
                        said |= {key(text), *term_keys(text)}
                for position, text in enumerate(shown[:cap]):
                    self.add(Gloss(entry_id=pk, lang=lang, text=text, position=position, source=source))
                    if lang == Language.RUSSIAN:
                        for index, word in enumerate(term_keys(text)):
                            self.add_term(pk, lang, word, 2 if index == 0 else 1)
        self.flush_rows()
        for (pk, term_lang, word), weight in self.terms.items():
            self.add(Term(entry_id=pk, lang=term_lang, key=word, weight=weight))
        self.flush_rows()

    def rank(self, path: Path) -> None:
        """Each entry's place on the frequency list: the best of its lemma's and its forms'."""
        ranks: dict[str, int] = {}
        with path.open(encoding="utf-8") as f:
            for position, line in enumerate(f, start=1):
                word = key(line.split(" ", 1)[0])
                if word:
                    ranks.setdefault(word, position)
        with connections[DATABASE].cursor() as cursor:
            cursor.execute("CREATE TEMP TABLE frequency (key TEXT PRIMARY KEY, rank INTEGER)")
            cursor.executemany("INSERT INTO frequency VALUES (%s, %s)", list(ranks.items()))
            cursor.execute(
                "UPDATE dictionary_entry SET rank = (SELECT MIN(r) FROM ("
                " SELECT f.rank AS r FROM frequency f WHERE f.key = dictionary_entry.key"
                " UNION ALL SELECT f.rank FROM dictionary_form o JOIN frequency f ON f.key = o.key"
                " WHERE o.entry_id = dictionary_entry.id))"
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
            report.counts[name] = model._default_manager.using(DATABASE).count()
        nouns = Entry.objects.using(DATABASE).filter(pos="noun")
        report.counts["nouns with an article"] = nouns.exclude(article="").count()
        report.counts["entries in Russian"] = (
            Entry.objects.using(DATABASE).filter(glosses__lang=Language.RUSSIAN).distinct().count()
        )
        return report


def build(sources: Sources, *, molex_path: Path | None, say: Callable[[str], Any]) -> Report:
    builder = Builder(say)
    with transaction.atomic(using=DATABASE):
        builder.clear()
        say("English Wiktionary")
        builder.read_english(sources.english)
        if molex_path:
            say(f"GiGaNT-Molex ({molex_path.name})")
            builder.read_molex(molex_path)
        say("Dutch Wiktionary")
        builder.read_dutch(sources.dutch)
        say("Russian Wiktionary")
        builder.read_russian(sources.russian)
        say("WikDict")
        builder.read_wikdict(sources)
        say("meanings and search terms")
        builder.write_glosses()
        say("frequency")
        builder.rank(sources.frequency)
        return builder.report()
