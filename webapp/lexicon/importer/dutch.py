"""Building the Dutch dictionary's database from the downloaded sources, in one transaction: pages keep reading the old
words until it commits, and since they have a database of their own, the main one is never locked meanwhile.

The order matters, each source filling what the ones before left out:
1. English Wiktionary (Dutch entries): the entries, English meanings, article, plural, diminutive, conjugation,
   examples; inflected forms with entries of their own are attached to their lemma.
2. GiGaNT-Molex, when given: its article wins (hand-checked), unless Wiktionary has meanings with `de` and others with
   `het` (het pad, de pad); its forms join their entries, and a noun Wiktionary
   lacks becomes an entry (for its article: compounds); not other parts of speech, nor a lemma that is already some
   word's form (Molex has `heb` and `ik` as nouns), all capitals or one letter: without a meaning they are noise.
   Then what a noun's meanings don't share goes to each (`nouns.py`).
3. Dutch Wiktionary: the perfect auxiliary, the article where still missing, more entries (compounds), English and
   Russian translations, the conjugation of verbs the English edition has no table for.
4. Russian Wiktionary and WikDict: the Russian meanings (best source first, at most `RUSSIAN_GLOSSES`), the English
   ones of entries that still have none, and the English and Russian words that find an entry (`Term`).
5. The frequency list: each entry's rank, by its lemma or any of its forms.
"""

from collections import defaultdict
from collections.abc import Callable
from dataclasses import astuple
from functools import partial
from pathlib import Path
from typing import Any

from django.db import connections, transaction

from ..dictionaries import DUTCH
from ..models import UNSURE, Entry, Evidence, Example, Gloss, Language
from ..normalize import key, strip_stress
from . import molex, nouns, wikdict, wiktionary
from .base import RU_OTHER_TABLE, SOURCE_WIKTIONARY, TERM_UNSURE, Builder, Report, term_keys
from .download import KAIKKI, RUSSIAN_WIKTIONARY, Sources

NONE = nouns.MeaningFacts()
SOURCE_DUTCH = "wiktionary-nl"
SOURCE_MOLEX = "molex"
ENGLISH_GLOSSES = 6
# where an English meaning comes from for an entry the English Wiktionary gave none, best first
EN_DUTCH, EN_WIKDICT, EN_WIKDICT_INFERRED = range(3)
EN_EVIDENCE = {EN_DUTCH: Evidence.DIRECT, EN_WIKDICT: Evidence.DIRECT, EN_WIKDICT_INFERRED: Evidence.INFERRED}
FREQUENCY = "https://raw.githubusercontent.com/hermitdave/FrequencyWords/master/content/2018/nl/nl_50k.txt"


class DutchSources(Sources):
    """Where each of Dutch's downloaded files is."""

    wikdict_pairs = ("nl-en", "nl-ru", "en-nl", "ru-nl")

    @property
    def english(self) -> Path:
        return self.folder / "wiktionary-en-dutch.jsonl.gz"

    @property
    def dutch(self) -> Path:
        return self.folder / "wiktionary-nl.jsonl.gz"

    @property
    def frequency(self) -> Path:
        return self.folder / "frequency-nl.txt"

    def molex(self) -> Path | None:
        """A GiGaNT-Molex zip put in the folder by hand, if there is one."""
        return next(iter(sorted(self.folder.glob("*[Mm]olex*.zip"))), None)

    def files(self) -> list[tuple[str, Path]]:
        return [
            (f"{KAIKKI}/Dutch/kaikki.org-dictionary-Dutch.jsonl.gz", self.english),
            (f"{KAIKKI}/downloads/nl/nl-extract.jsonl.gz", self.dutch),
            (RUSSIAN_WIKTIONARY, self.russian),
            (FREQUENCY, self.frequency),
        ]


class DutchBuilder(Builder):
    def __init__(self, say: Callable[[str], None]) -> None:
        super().__init__(DUTCH.slug, say)
        self.english: set[int] = set()  # entries with an English meaning from the English Wiktionary
        self.conjugated: set[int] = set()
        self.articles: dict[int, str] = {}
        self.form_keys: set[str] = set()  # every form's key so far
        self.english_extra: defaultdict[int, list[tuple[int, str]]] = defaultdict(list)
        self.nouns: defaultdict[int, list[nouns.NounRecord]] = defaultdict(list)  # Wiktionary's, with meanings
        self.molex_nouns: dict[int, list[nouns.MolexNoun]] = {}
        self.differing = 0  # nouns whose meanings don't share an article, plural or diminutive
        self.positions: defaultdict[int, int] = defaultdict(int)  # English meanings so far

    def remember(self, entry: Entry) -> None:
        super().remember(entry)
        if entry.article:
            assert entry.pk is not None
            self.articles[entry.pk] = entry.article

    def add_form(self, entry_id: int, form: str, tags: str, source: str) -> None:
        super().add_form(entry_id, form, tags, source)
        self.form_keys.add(key(form))

    def read_english(self, path: Path) -> None:
        forms_of: list[wiktionary.FormOf] = []
        for item in wiktionary.read_english(path):
            self.accept("the English Wiktionary")
            if isinstance(item, wiktionary.FormOf):
                forms_of.append(item)
                continue
            entry = Entry(
                lemma=item.lemma,
                pos=item.pos,
                article=item.article,
                plural=next(iter(item.plurals), ""),
                diminutive=next(iter(item.diminutives), ""),
                verb_class=item.verb_class,
                sources=SOURCE_WIKTIONARY,
            )
            self.new_entry(entry, partial(self.english_rows, item=item))
        self.flush_entries()
        for item in forms_of:
            target = self.resolve(item.lemma, item.pos)
            if target:
                self.add_form(target[0], item.form, item.tags, SOURCE_WIKTIONARY)
        self.flush_rows()

    def english_rows(self, pk: int, item: wiktionary.EnglishEntry) -> None:
        if item.pos == "noun" and item.glosses:
            record = nouns.NounRecord(
                meanings=list(enumerate(item.articles, start=self.positions[pk])),
                plurals=item.plurals,
                diminutives=item.diminutives,
                no_plural=item.no_plural,
                no_diminutive=item.no_diminutive,
            )
            self.nouns[pk].append(record)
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
            if pk in self.nouns:
                self.molex_nouns[pk] = list(lemma.nouns.values())
            elif lemma.article and self.articles.get(pk) != lemma.article:
                articles.append((lemma.article, pk))
                self.articles[pk] = lemma.article
            tagged.append((f",{SOURCE_MOLEX}", pk))
            self.molex_forms(pk, lemma)
        self.flush_entries()
        self.update("article", articles)
        with connections[self.database].cursor() as cursor:
            cursor.executemany("UPDATE lexicon_entry SET sources = sources || %s WHERE id = %s", tagged)
        self.flush_rows()

    def write_nouns(self) -> None:
        """Each noun's article, plural and diminutive, on the entry or on the meanings that have their own."""
        entries: list[tuple[str, str, str, int]] = []
        meanings: list[tuple[str, str, str, int, int]] = []
        for pk, records in self.nouns.items():
            facts = nouns.resolve(records, self.molex_nouns.get(pk, []))
            if facts.article:
                self.articles[pk] = facts.article
            entries.append((self.articles.get(pk, ""), facts.plural, facts.diminutive, pk))
            for position, own in facts.meanings.items():
                meanings.append((own.article, own.plural, own.diminutive, pk, position))
            self.differing += len({astuple(facts.meanings.get(p, NONE)) for r in records for p, _ in r.meanings}) > 1
        with connections[self.database].cursor() as cursor:
            cursor.executemany(
                "UPDATE lexicon_entry SET article = %s, plural = %s, diminutive = %s WHERE id = %s", entries
            )
            cursor.executemany(
                "UPDATE lexicon_gloss SET article = %s, plural = %s, diminutive = %s "
                "WHERE entry_id = %s AND lang = 'en' AND position = %s",
                meanings,
            )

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
            self.accept("the Dutch Wiktionary")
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
            self.english_extra[pk].append((EN_DUTCH, text))
            self.add_term(pk, Language.ENGLISH, key(text), 3)
        for text in item.russian:
            self.russian[pk].append((RU_OTHER_TABLE, strip_stress(text)))
        if item.pos == "verb" and pk not in self.conjugated and item.forms:
            for form, tags in item.forms:
                self.add_form(pk, form, tags, SOURCE_DUTCH)
            self.conjugated.add(pk)

    def read_wikdict(self, sources: DutchSources) -> None:
        self.read_russian_wikdict(sources, DUTCH.language)
        for pair in wikdict.read(sources.wikdict("nl-en")):
            self.accept("WikDict nl-en")
            for pk in self.resolve(pair.word, pair.pos):
                self.english_extra[pk] += [
                    (EN_WIKDICT if pair.good else EN_WIKDICT_INFERRED, text) for text in pair.translations
                ]
        for pair in wikdict.read(sources.wikdict("en-nl")):
            self.accept("WikDict en-nl")
            for dutch in pair.translations:
                for pk in self.resolve(dutch, pair.pos):
                    self.add_reverse_term(pk, Language.ENGLISH, key(pair.word), good=pair.good)

    def write_glosses(self) -> None:
        """The Russian meanings, and the English ones of entries the English Wiktionary gave none."""
        self.write_russian()
        for pk, candidates in self.english_extra.items():
            for rank, text in candidates:
                if EN_EVIDENCE[rank] not in UNSURE:  # so it finds the word above one an English word only gave back
                    for word in term_keys(text):
                        self.add_term(pk, Language.ENGLISH, word, 1)
            if pk not in self.english:
                shown = self.add_ranked_glosses(
                    pk,
                    Language.ENGLISH,
                    candidates,
                    cap=ENGLISH_GLOSSES,
                    source=SOURCE_DUTCH,
                    evidence=EN_EVIDENCE,
                )
                for text, _ in shown:
                    for word in term_keys(text):
                        self.add_term(pk, Language.ENGLISH, word, TERM_UNSURE)
        self.write_terms()

    def coverage(self) -> dict[str, int]:
        verbs = Entry.objects.using(self.database).filter(pos="verb").exclude(auxiliary="")
        return super().coverage() | {"verbs with an auxiliary (the Dutch Wiktionary)": verbs.count()}

    def report(self) -> Report:
        report = super().report()
        entries = Entry.objects.using(self.database)
        report.counts["entries with only unsure English"] = self.only_unsure(Language.ENGLISH)
        report.counts["nouns with an article"] = entries.filter(pos="noun").exclude(article="").count()
        report.counts["nouns that differ by meaning"] = self.differing
        return report


def build(
    sources: DutchSources, *, molex_path: Path | None, say: Callable[[str], Any], allow_shrink: bool = False
) -> Report:
    builder = DutchBuilder(say)
    with transaction.atomic(using=builder.database):
        before = builder.coverage()
        entries = Entry.objects.using(builder.database)
        if not molex_path and entries.filter(sources__contains=SOURCE_MOLEX).exists():
            say("warning: the dictionary there now has GiGaNT-Molex's nouns; this build will not")
        pairs = [sources.wikdict(pair) for pair in sources.wikdict_pairs]
        builder.expect("the English Wiktionary", "the Dutch Wiktionary", "the Russian Wiktionary", "the frequency list")
        builder.expect(*(f"WikDict {pair}" for pair in sources.wikdict_pairs))
        builder.clear()
        say("English Wiktionary")
        with builder.reading(sources.english):
            builder.read_english(sources.english)
        if molex_path:
            say(f"GiGaNT-Molex ({molex_path.name})")
            builder.read_molex(molex_path)
        builder.write_nouns()
        say("Dutch Wiktionary")
        with builder.reading(sources.dutch):
            builder.read_dutch(sources.dutch)
        say("Russian Wiktionary")
        with builder.reading(sources.russian):
            builder.read_russian(sources.russian, DUTCH.language)
        say("WikDict")
        with builder.reading(*pairs):
            builder.read_wikdict(sources)
        say("meanings and search terms")
        builder.write_glosses()
        say("frequency")
        with builder.reading(sources.frequency):
            builder.rank(sources.frequency)
        builder.index_examples()
        builder.verify(before, allow_shrink=allow_shrink)
        return builder.report()
