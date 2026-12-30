"""Wiktionary, as extracted by wiktextract (https://kaikki.org): one JSON object per line, gzipped.

Three editions, each read for what it does best:
- English Wiktionary, Dutch entries (`read_english`): the backbone. Lemmas, English meanings, the article (`nl-noun`'s
  gender), plural, diminutive, the full conjugation table, examples, and inflected forms pointing at their lemma.
- Dutch Wiktionary (`read_dutch`): the perfect-tense auxiliary (its conjugation pages, per meaning), the article of
  many more nouns (compounds), translations into English and Russian.
- Russian Wiktionary (`read_russian`, for any language): its words defined in Russian, and Russian words
  translated into it.
"""

import gzip
import json
import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

# The parts of speech kept (wiktextract's names); affixes, symbols and characters are left out.
POS = frozenset(
    {
        "noun",
        "verb",
        "adj",
        "adv",
        "name",
        "pron",
        "prep",
        "conj",
        "intj",
        "num",
        "det",
        "article",
        "particle",
        "phrase",
        "prep_phrase",
        "proverb",
        "contraction",
        "postp",
        "circumpos",
    }
)

# `nl-noun`'s first argument: m, f, c (common), p (plural only) take de; n takes het
_GENDER_ARTICLE = {"m": "de", "f": "de", "c": "de", "p": "de", "mf": "de", "mfbysense": "de", "n": "het"}
_TAG_ARTICLE = {"masculine": "de", "feminine": "de", "common-gender": "de", "neuter": "het"}
BOTH = "de/het"
_NO_FORM_TAGS = frozenset({"table-tags", "inflection-template", "class"})
EXAMPLES_PER_ENTRY = 3


def lines(path: Path) -> Iterator[str]:
    with gzip.open(path, "rt", encoding="utf-8") as f:
        yield from f


def article_of(articles: Iterable[str]) -> str:
    """The article ("de", "het", "de/het" or "") from the articles a word is given."""
    found = set(articles)
    if {"de", "het"} <= found:
        return BOTH
    return next(iter(found), "")


def gender_article(argument: str) -> str:
    """The article from `nl-noun`'s gender argument (`m`, `n`, `f,m`, `m,f<q:rarely>`, ...)."""
    genders = re.sub(r"<[^>]*>", "", argument).replace("/", ",").split(",")
    return article_of(_GENDER_ARTICLE[g] for g in (g.strip() for g in genders) if g in _GENDER_ARTICLE)


def _form_of(senses: list[dict[str, Any]]) -> bool:
    return bool(senses) and all({"form-of", "alt-of"} & set(s.get("tags", ())) for s in senses)


def _clean(form: str) -> str:
    return form.strip() if form.strip() not in {"", "-", "—"} else ""


@dataclass
class EnglishEntry:
    lemma: str
    pos: str
    article: str = ""
    verb_class: str = ""
    glosses: list[str] = field(default_factory=list)
    articles: list[str] = field(default_factory=list)  # of each meaning (nouns): its own gender's, else the word's
    plurals: list[str] = field(default_factory=list)
    diminutives: list[str] = field(default_factory=list)
    no_plural: bool = False  # said to have none, not just without one
    no_diminutive: bool = False
    examples: list[tuple[str, str]] = field(default_factory=list)
    forms: list[tuple[str, str]] = field(default_factory=list)  # (form, space-separated tags)
    conjugated: bool = False  # it has a full conjugation table


@dataclass
class FormOf:
    """An inflected form with an entry of its own (`liep`: past singular of `lopen`)."""

    form: str
    pos: str
    lemma: str
    tags: str


def read_english(path: Path) -> Iterator[EnglishEntry | FormOf]:
    for line in lines(path):
        data = json.loads(line)
        word, pos, senses = data.get("word", ""), data.get("pos", ""), data.get("senses", [])
        if pos not in POS or not word:
            continue
        if _form_of(senses):
            for sense in senses:
                tags = " ".join(t for t in sense.get("tags", ()) if t not in {"form-of", "alt-of"})
                for target in sense.get("form_of", []) + sense.get("alt_of", []):
                    if target.get("word"):
                        yield FormOf(word, pos, target["word"], tags)
            continue
        entry = EnglishEntry(word, pos)
        kept: list[set[str]] = []  # the tags of each meaning
        articles: list[str] = [
            gender_article(template.get("args", {}).get("1", ""))
            for template in data.get("head_templates", [])
            if template.get("name") == "nl-noun"
        ]
        for sense in senses:
            if "form-of" in sense.get("tags", ()):
                continue
            articles += [_TAG_ARTICLE[t] for t in sense.get("tags", ()) if t in _TAG_ARTICLE and pos == "noun"]
            glosses = sense.get("glosses") or []
            if glosses:
                entry.glosses.append(glosses[-1])
                kept.append(set(sense.get("tags", ())))
            for example in sense.get("examples", []):
                text, translation = example.get("text", ""), example.get("translation") or example.get("english", "")
                if text and translation and len(entry.examples) < EXAMPLES_PER_ENTRY:
                    entry.examples.append((text, translation))
        if pos == "noun":
            entry.article = article_of(part for a in articles if a for part in a.split("/"))
            entry.articles = [
                article_of(_TAG_ARTICLE[t] for t in tags if t in _TAG_ARTICLE) or entry.article for tags in kept
            ]
            entry.no_plural = bool(kept) and all("uncountable" in tags for tags in kept)
            entry.no_diminutive = bool(kept) and all("no-diminutive" in tags for tags in kept)
        for item in data.get("forms", []):
            tags = item.get("tags", [])
            form = _clean(item.get("form", ""))
            if "table-tags" in tags and form != "no-table-tags":
                entry.verb_class = form
            if not form or _NO_FORM_TAGS & set(tags):
                continue
            if "inflection-template" in tags:
                continue
            entry.forms.append((form, " ".join(tags)))
            if pos == "noun" and tags == ["plural"]:
                entry.plurals.append(form)
            if pos == "noun" and "diminutive" in tags:
                entry.diminutives.append(form)
        entry.conjugated = any(t.get("name", "").startswith("nl-conj") for t in data.get("inflection_templates", []))
        yield entry


@dataclass
class DutchEntry:
    lemma: str
    pos: str
    article: str = ""
    auxiliaries: set[str] = field(default_factory=set)
    english: list[str] = field(default_factory=list)
    russian: list[str] = field(default_factory=list)
    forms: list[tuple[str, str]] = field(default_factory=list)  # simple tenses only, for verbs


# Dutch Wiktionary's conjugation pages also list compound tenses ("zal lopen", "ben gelopen"): the perfect gives the
# auxiliary, and only simple forms are kept as forms.
_COMPOUND = frozenset({"perfect", "future", "conditional", "passive", "long-form", "short-form", "pluperfect"})
_AUXILIARY = {"heb": "hebben", "hebben": "hebben", "ben": "zijn", "zijn": "zijn"}


def _translations(data: dict[str, Any]) -> Iterator[dict[str, Any]]:
    yield from data.get("translations", [])
    for sense in data.get("senses", []):
        yield from sense.get("translations", [])


def read_dutch(path: Path) -> Iterator[DutchEntry]:
    for line in lines(path):
        if '"nl"' not in line:  # whatever the JSON's spacing; the field itself is checked below
            continue
        data = json.loads(line)
        word, pos, senses = data.get("word", ""), data.get("pos", ""), data.get("senses", [])
        if data.get("lang_code") != "nl" or pos not in POS or not word or _form_of(senses):
            continue
        if "form-of" in data.get("tags", ()):
            continue
        entry = DutchEntry(word, pos)
        if pos == "noun":
            tags = set(data.get("tags", ())) | {*s.get("tags", ()) for s in senses}
            entry.article = article_of(_TAG_ARTICLE[t] for t in tags if t in _TAG_ARTICLE)
        for translation in _translations(data):
            target = (translation.get("word") or "").strip()
            if target and translation.get("lang_code") == "en":
                entry.english.append(target)
            elif target and translation.get("lang_code") == "ru":
                entry.russian.append(target)
        for item in data.get("forms", []):
            tags = set(item.get("tags", ()))
            form = _clean(item.get("form", ""))
            if not form or form.endswith("."):  # "ev." (enkelvoud): a table's note, not a form
                continue
            if {"perfect", "present", "first-person"} <= tags and "passive" not in tags:
                auxiliary = _AUXILIARY.get(form.split()[0])
                if auxiliary:
                    entry.auxiliaries.add(auxiliary)
            elif pos == "verb" and not tags & _COMPOUND and " " not in form.removeprefix("te "):
                entry.forms.append((form, " ".join(item.get("tags", ()))))
        if pos == "verb":
            entry.auxiliaries = auxiliaries(entry.auxiliaries, {*s.get("tags", ()) for s in senses})
        yield entry


def auxiliaries(table: set[str], sense_tags: set[str]) -> set[str]:
    """The perfect auxiliary from the conjugation page and the meanings' tags. A page lists `ben opgebeld` (the passive)
    beside `heb opgebeld` under the same tags, so when it offers both, the meanings decide: an ergative one takes zijn,
    a transitive or unergative one hebben. Meanings without such tags leave the page's answer."""
    ergative = "ergative" in sense_tags
    other = bool(sense_tags & {"unergative", "transitive", "intransitive", "reflexive"})
    if not ergative and not other:
        return table
    if len(table) == 1:
        return table
    return ({"zijn"} if ergative else set()) | ({"hebben"} if other or not ergative else set())


@dataclass
class RussianDefined:
    """An entry of the Russian Wiktionary for a word of another language: its meanings, in Russian."""

    lemma: str
    pos: str
    glosses: list[str]


@dataclass
class RussianTranslated:
    """A Russian entry whose translations include words of the language read for."""

    word: str
    pos: str
    words: list[str]


def read_russian(path: Path, language: str) -> Iterator[RussianDefined | RussianTranslated]:
    quoted = f'"{language}"'
    for line in lines(path):
        if quoted not in line:  # neither a word of the language nor translated into it
            continue
        data = json.loads(line)
        word, pos, lang = data.get("word", ""), data.get("pos", ""), data.get("lang_code")
        if not word:
            continue
        if lang == language:
            glosses = [s["glosses"][-1] for s in data.get("senses", []) if s.get("glosses")]
            if glosses and pos in POS:
                yield RussianDefined(word, pos, glosses)
        elif lang == "ru":
            found = [t["word"].strip() for t in _translations(data) if t.get("lang_code") == language and t.get("word")]
            if found:
                yield RussianTranslated(word, pos, found)
