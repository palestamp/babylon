"""Tiny sources in the real formats (wiktextract JSONL, WikDict SQLite, a GiGaNT-Molex zip, the frequency list), and
a test case whose dictionary database is built from them by the real importer."""

import gzip
import io
import json
import sqlite3
import tempfile
import zipfile
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from django.test import TestCase

from lexicon import dictionaries
from lexicon.importer.base import Report
from lexicon.importer.dutch import DutchSources, build

DATABASE = dictionaries.DUTCH.slug


def conjugated(forms: list[tuple[str, str]], kind: str, template: str) -> list[dict[str, Any]]:
    head = [
        {"form": kind, "tags": ["table-tags"]},
        {"form": template, "tags": ["inflection-template"]},
    ]
    return head + [{"form": form, "tags": tags.split()} for form, tags in forms]


TAGS = {"n": "neuter", "m": "masculine", "f": "feminine", "c": "common-gender"}


def noun(
    word: str, gender: str, *glosses: str, plural: str = "", diminutive: str = "", tags: str = ""
) -> dict[str, Any]:
    """A Dutch noun as the English Wiktionary has it; `tags`: more of each meaning's."""
    forms = [{"form": plural, "tags": ["plural"]}] if plural else []
    forms += [{"form": diminutive, "tags": ["diminutive", "neuter"]}] if diminutive else []
    meaning = [*sorted(TAGS[one] for one in gender.split(",")), *tags.split()]
    return {
        "word": word,
        "pos": "noun",
        "head_templates": [{"name": "nl-noun", "args": {"1": gender}}],
        "forms": forms,
        "senses": [{"glosses": [gloss], "tags": meaning} for gloss in glosses],
    }


ENGLISH: list[dict[str, Any]] = [
    {
        "word": "huis",
        "pos": "noun",
        "head_templates": [{"name": "nl-noun", "args": {"1": "n", "2": "-zen", "3": "+"}}],
        "forms": [{"form": "huizen", "tags": ["plural"]}, {"form": "huisje", "tags": ["diminutive", "neuter"]}],
        "senses": [
            {
                "glosses": ["a house, home; residence"],
                "tags": ["neuter"],
                "examples": [{"text": "Ik woon in een klein huis.", "translation": "I live in a small house."}],
            }
        ],
    },
    # three words spelt alike, one entry
    noun("pad", "n", "path (narrow road, usually unpaved)", plural="paden", diminutive="paadje"),
    noun("pad", "f", "toad (an amphibian of the order Anura)", plural="padden", diminutive="padje"),
    noun("pad", "c", "the slot in the frame that accepts the axle of the wheel", plural="padden", diminutive="padje"),
    noun("deksel", "n,m", "lid (top or cover of a container)", plural="deksels", diminutive="dekseltje"),  # either
    noun("belastingtarief", "f", "tax rate", plural="belastingtarieven"),  # Molex: het
    {
        "word": "lopen",
        "pos": "verb",
        "inflection_templates": [{"name": "nl-conj-st"}],
        "forms": conjugated(
            [
                ("lopen", "infinitive"),
                ("loop", "first-person present singular"),
                ("liep", "first-person past singular"),
                ("loopt", "present second-person singular"),
                ("liep", "past second-person singular"),
                ("loopt", "formal present second-person singular"),
                ("loopt", "present singular third-person"),
                ("liep", "past singular third-person"),
                ("lopen", "plural present"),
                ("liepen", "past plural"),
                ("lope", "archaic present singular subjunctive"),
                ("loop", "imperative present singular"),
                ("lopend", "participle present"),
                ("gelopen", "participle past"),
            ],
            "strong",
            "nl-conj-st",
        ),
        "senses": [{"glosses": ["to run, go fast on one's own legs"]}, {"glosses": ["to walk"]}],
    },
    {
        "word": "opbellen",
        "pos": "verb",
        "inflection_templates": [{"name": "nl-conj-wk"}],
        "forms": conjugated(
            [
                ("bel op", "first-person main-clause present singular"),
                ("belde op", "first-person main-clause past singular"),
                ("opbel", "first-person present singular subordinate-clause"),
                ("belt op", "main-clause present second-person singular"),
                ("belde op", "main-clause past second-person singular"),
                ("opbelt", "present second-person singular subordinate-clause"),
                ("belt op", "main-clause present singular third-person"),
                ("belde op", "main-clause past singular third-person"),
                ("opbelt", "present singular subordinate-clause third-person"),
                ("bellen op", "main-clause plural present"),
                ("belden op", "main-clause past plural"),
                ("opbellen", "plural present subordinate-clause"),
                ("bel op", "imperative main-clause present singular"),
                ("opgebeld", "main-clause participle past"),
            ],
            "separable weak",
            "nl-conj-wk",
        ),
        "senses": [{"glosses": ["to call (up) (to contact by telephone)"]}],
    },
    {
        "word": "liep",
        "pos": "verb",
        "senses": [
            {
                "glosses": ["singular past indicative of lopen"],
                "tags": ["form-of", "past"],
                "form_of": [{"word": "lopen"}],
            }
        ],
    },
    {
        "word": "groot",
        "pos": "adj",
        "forms": [
            {"form": "grote", "tags": ["definite", "positive"]},
            {"form": "groter", "tags": ["comparative"]},
            {"form": "grootst", "tags": ["superlative"]},
        ],
        "senses": [{"glosses": ["big, large, great"]}],
    },
    {"word": "gezellig", "pos": "adj", "senses": [{"glosses": ["cosy, convivial"]}]},
    {"word": "zuchten", "pos": "verb", "senses": [{"glosses": ["to sigh"]}]},  # no table: generated
    {"word": "-heid", "pos": "suffix", "senses": [{"glosses": ["-ness"]}]},  # left out
]

DUTCH: list[dict[str, Any]] = [
    {
        "word": "lopen",
        "lang_code": "nl",
        "pos": "verb",
        "senses": [{"glosses": ["gaan"], "tags": ["ergative"]}, {"glosses": ["stappen"], "tags": ["unergative"]}],
        "forms": [
            {"form": "ben gelopen", "tags": ["perfect", "present", "first-person"]},
            {"form": "heb gelopen", "tags": ["perfect", "present", "first-person"]},
        ],
    },
    {
        "word": "opbellen",
        "lang_code": "nl",
        "pos": "verb",
        "senses": [{"glosses": ["iemand telefonisch bereiken"], "tags": ["transitive"]}],
        "forms": [
            {"form": "heb opgebeld", "tags": ["perfect", "present", "first-person"]},
            {"form": "ben opgebeld", "tags": ["perfect", "present", "first-person"]},  # the passive
        ],
    },
    {
        "word": "huis",
        "lang_code": "nl",
        "pos": "noun",
        "tags": ["neuter"],
        "senses": [{"glosses": ["gebouw"]}],
        "translations": [{"lang_code": "ru", "word": "дом"}, {"lang_code": "en", "word": "house"}],
    },
    {
        "word": "tuinhuis",
        "lang_code": "nl",
        "pos": "noun",
        "tags": ["neuter"],
        "senses": [{"glosses": ["huisje in de tuin"]}],
    },
    {
        "word": "celebreren",
        "lang_code": "nl",
        "pos": "verb",
        "senses": [{"glosses": ["vieren"]}],
        "translations": [{"lang_code": "en", "word": "celebrate"}],
        "forms": [
            {"form": "celebreer", "tags": ["indicative", "imperfect", "present", "singular", "first-person"]},
            {"form": "celebreert", "tags": ["indicative", "imperfect", "present", "singular", "third-person"]},
            {"form": "celebreerde", "tags": ["indicative", "imperfect", "past", "singular", "first-person"]},
            {"form": "zal celebreren", "tags": ["indicative", "future", "singular", "first-person"]},
            {"form": "ev.", "tags": ["imperative"]},
            {"form": "gecelebreerd", "tags": ["past", "participle"]},
        ],
    },
    {"word": "huis", "lang_code": "de", "pos": "noun", "senses": [{"glosses": ["not Dutch"]}]},
]

RUSSIAN: list[dict[str, Any]] = [
    {"word": "huis", "lang_code": "nl", "pos": "noun", "senses": [{"glosses": ["дом, здание"]}]},
    {"word": "дом", "lang_code": "ru", "pos": "noun", "translations": [{"lang_code": "nl", "word": "huis"}]},
    {"word": "жаба", "lang_code": "ru", "pos": "noun", "translations": [{"lang_code": "nl", "word": "pad"}]},
]

# (lexentry, written_rep, trans_list, score, is_good)
WIKDICT: dict[str, list[tuple[str | None, str, str, float, int]]] = {
    "nl-ru": [
        ("nld/huis__noun__1", "huis", "дом | жилище", 200.0, 1),
        ("nld/pad__noun__1", "pad", "тропа́", 50.0, 1),
        ("nld/pad__noun__2", "pad", "пробздеться", 0.5, 0),  # inferred, low score: dropped
        ("nld/gezellig__adjc__1", "gezellig", "[[уютный|ую́тный]]", 11.0, 0),  # inferred, scored: kept
    ],
    "ru-nl": [("rus/дом__сущ__1", "дом", "huis", 20.0, 1), ("rus/уют__сущ__1", "уютно (в доме)", "gezellig", 2.0, 0)],
    "nl-en": [("nld/celebreren__verb__1", "celebreren", "celebrate", 10.0, 1)],
    "en-nl": [("eng/house__Noun__1", "house", "huis", 50.0, 1), (None, "path", "pad", 12.0, 1)],
}

# as in molex_22_02_2022.tsv: lemma id, lemma (a trailing space happens), lemma POS, form id, form, form POS
MOLEX = [
    ("l58571", "pad ", "NOU-C(gender=m/f,number=sg)", "a29491", "pad", "NOU-C(number=sg)"),
    ("l58571", "pad ", "NOU-C(gender=m/f,number=sg)", "a118744", "padden", "NOU-C(number=pl)"),
    ("l146120", "pad", "NOU-C(gender=m/f,number=sg)", "a561112", "pads", "NOU-C(number=pl)"),
    ("l58570", "pad", "NOU-C(gender=n,number=sg)", "a219224", "paden", "NOU-C(number=pl)"),
    ("l17277", "deksel", "NOU-C(gender=m/n,number=sg)", "a96212", "deksels", "NOU-C(number=pl)"),
    ("l7812", "belastingtarief", "NOU-C(gender=n,number=sg)", "a7", "belastingtarieven", "NOU-C(number=pl)"),
    ("l2", "fiets", "NOU-C(gender=f,number=sg)", "a3", "fiets", "NOU-C(number=sg)"),
    ("l2", "fiets", "NOU-C(gender=f,number=sg)", "a4", "fietsen", "NOU-C(number=pl)"),
    ("l3", "fietsen", "VRB", "a5", "fietsen", "VRB(finiteness=inf)"),
    ("l3", "fietsen", "VRB", "a6", "fietste", "VRB(finiteness=fin,mood=ind,tense=past,NA=sg)"),
    ("l4", "kaaimantaks", "NOU-C(gender=m/f,number=sg)", "a7", "kaaimantaks", "NOU-C(number=sg)"),
    ("l5", "1 aprilmopje", "NOU-C(gender=n,number=sg)", "a8", "1 aprilmopje", "NOU-C(number=sg)"),
    ("l6", "op", "ADP", "a9", "op", "ADP"),
    # Molex junk: a verb form as a noun, an abbreviation, a lone letter
    ("l7", "liep", "NOU-C(gender=m,number=sg)", "a10", "liep", "NOU-C(number=sg)"),
    ("l8", "ME", "NOU-C(gender=m,number=sg)", "a11", "ME", "NOU-C(number=sg)"),
    ("l9", "n", "NOU-C(gender=m,number=sg)", "a12", "n", "NOU-C(number=sg)"),
]

FREQUENCY = ["het 1000", "huis 500", "liep 400", "groot 300", "pad 100"]


def write_jsonl(path: Path, items: list[dict[str, Any]]) -> None:
    with gzip.open(path, "wt", encoding="utf-8") as f:
        f.writelines(json.dumps(item, ensure_ascii=False) + "\n" for item in items)


def write_wikdict(path: Path, rows: list[tuple[str | None, str, str, float, int]]) -> None:
    connection = sqlite3.connect(path)
    connection.execute(
        "CREATE TABLE translation (lexentry, sense_num, sense, written_rep, trans_list, score, is_good, importance)"
    )
    connection.executemany(
        "INSERT INTO translation VALUES (?, NULL, NULL, ?, ?, ?, ?, 0)",
        rows,
    )
    connection.commit()
    connection.close()


def write_molex(path: Path, rows: Sequence[tuple[str, ...]], *, nested: bool = True) -> None:
    """A zip laid out as the release is: the TSV in a zip of its own under Data/ (or plainly, `nested=False`)."""
    tsv = "".join("\t".join(row) + "\n" for row in rows)
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("GiGaNT-Molex2.0/Docs/voorwaarden.pdf", b"%PDF")
        if not nested:
            archive.writestr("molex/molex.tsv", tsv)
            return
        inner = io.BytesIO()
        with zipfile.ZipFile(inner, "w") as data:
            data.writestr("molex_22_02_2022.tsv", tsv)
            data.writestr("README.txt", "Het tsv bestand heeft de volgende kolommen")
        archive.writestr("GiGaNT-Molex2.0/Data/molex_22_02_2022.tsv.zip", inner.getvalue())


def write_sources(folder: Path) -> DutchSources:
    sources = DutchSources(folder)
    write_jsonl(sources.english, ENGLISH)
    write_jsonl(sources.dutch, DUTCH)
    write_jsonl(sources.russian, RUSSIAN)
    for pair, rows in WIKDICT.items():
        write_wikdict(sources.wikdict(pair), rows)
    sources.frequency.write_text("\n".join(FREQUENCY) + "\n", encoding="utf-8")
    return sources


class DutchCase(TestCase):
    """A dictionary built from the sources above (with GiGaNT-Molex), once per class."""

    databases = {"default", DATABASE}
    with_molex = True
    sources: DutchSources
    molex_path: Path | None
    report: Report

    @classmethod
    def setUpTestData(cls) -> None:
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.sources = write_sources(Path(folder.name))
        molex_path = Path(folder.name) / "GiGaNT-Molex_2.0.zip"
        write_molex(molex_path, MOLEX)
        cls.molex_path = molex_path if cls.with_molex else None
        cls.report = build(cls.sources, molex_path=cls.molex_path, say=lambda _: None)
