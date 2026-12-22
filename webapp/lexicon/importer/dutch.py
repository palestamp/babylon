"""Building the Dutch dictionary's database from the downloaded sources, in one transaction: pages keep reading the old
words until it commits, and since they have a database of their own, the main one is never locked meanwhile.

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

from collections import defaultdict
from collections.abc import Callable
from functools import partial
from pathlib import Path
from typing import Any

from django.db import connections, transaction

from ..dictionaries import DUTCH
from ..models import Entry, Example, Gloss, Language
from ..normalize import key, strip_stress
from . import molex, wikdict, wiktionary
from .base import Builder, Report, term_keys
from .download import KAIKKI, RUSSIAN_WIKTIONARY, Sources

SOURCE_WIKTIONARY = "wiktionary"
SOURCE_DUTCH = "wiktionary-nl"
SOURCE_RUSSIAN = "wiktionary-ru"
SOURCE_MOLEX = "molex"
SOURCE_WIKDICT = "wikdict"
RUSSIAN_GLOSSES = 8
ENGLISH_GLOSSES = 6
WEAK_AFTER = 3  # Russian meanings from weak sources are added only to fewer than this many
FREQUENCY = "https://raw.githubusercontent.com/hermitdave/FrequencyWords/master/content/2018/nl/nl_50k.txt"

# Where a Russian meaning comes from, best first (lower is shown first)
RU_DEFINED, RU_DUTCH_TABLE, RU_WIKDICT, RU_TRANSLATED, RU_WIKDICT_INFERRED = range(1, 6)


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
        self.russian: defaultdict[int, list[tuple[int, str]]] = defaultdict(list)
        self.english_extra: defaultdict[int, list[tuple[int, str]]] = defaultdict(list)
        self.english_articles: defaultdict[int, set[str]] = defaultdict(set)  # several etymologies: het pad, de pad
        self.positions: defaultdict[int, int] = defaultdict(int)  # English meanings so far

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
        with connections[self.database].cursor() as cursor:
            cursor.executemany("UPDATE lexicon_entry SET sources = sources || %s WHERE id = %s", tagged)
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

    def read_wikdict(self, sources: DutchSources) -> None:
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
        """The Russian meanings, and the English ones of entries the English Wiktionary gave none."""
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
        for pk, candidates in self.english_extra.items():
            if pk not in self.english:
                self.add_ranked_glosses(pk, Language.ENGLISH, candidates, cap=ENGLISH_GLOSSES, source=SOURCE_DUTCH)
        self.write_terms()

    def report(self) -> Report:
        report = super().report()
        entries = Entry.objects.using(self.database)
        report.counts["nouns with an article"] = entries.filter(pos="noun").exclude(article="").count()
        report.counts["entries in Russian"] = entries.filter(glosses__lang=Language.RUSSIAN).distinct().count()
        return report


def build(sources: DutchSources, *, molex_path: Path | None, say: Callable[[str], Any]) -> Report:
    builder = DutchBuilder(say)
    with transaction.atomic(using=builder.database):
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
