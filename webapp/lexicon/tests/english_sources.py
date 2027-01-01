"""Tiny English sources in the real formats, and a test case whose English database is built from them by the real
importer."""

import io
import tarfile
import tempfile
from pathlib import Path
from typing import Any

from django.test import TestCase

from lexicon import dictionaries
from lexicon.importer.base import Report
from lexicon.importer.english import EnglishSources, build

from .sources import write_jsonl, write_wikdict

DATABASE = dictionaries.ENGLISH.slug


def word(lemma: str, pos: str, *senses: dict[str, Any], **extra: Any) -> dict[str, Any]:
    return {"word": lemma, "pos": pos, "lang_code": "en", "senses": list(senses), **extra}


def sense(*glosses: str, **extra: Any) -> dict[str, Any]:
    return {"glosses": list(glosses), **extra}


def forms(*pairs: tuple[str, str]) -> list[dict[str, Any]]:
    return [{"form": form, "tags": tags.split()} for form, tags in pairs]


def of(target: str, gloss: str, tags: str, *, kind: str = "alt") -> dict[str, Any]:
    """A meaning that only points at another word (`alt_of` or `form_of`)."""
    return {"glosses": [gloss], "tags": [*tags.split(), f"{kind}-of"], f"{kind}_of": [{"word": target}]}


ENGLISH: list[dict[str, Any]] = [
    word(
        "sanction",
        "noun",
        sense(
            "An approval, by an authority.",
            tags=["countable"],
            examples=[
                {"text": "They fished there with sanction from the government.", "type": "example"},
                {
                    "text": "Without the sanction of the king.",
                    "ref": "1611, The Holy Bible, Ezra:",
                    "type": "quotation",
                },
                {"text": "He felt glad that she had acted without his sanction.", "ref": "1862, Anthony Trollope:"},
            ],
            translations=[{"lang_code": "ru", "word": "са́нкция"}, {"lang_code": "ru", "word": "одобре́ние"}],
        ),
        sense("A penalty intended to ensure compliance.", tags=["in-plural"], topics=["law"]),
        forms=forms(("sanctions", "plural")),
        sounds=[{"ipa": "/ˈsæŋkʃən/"}, {"ipa": "/ˈseɪŋkʃən/", "tags": ["US"]}],
        etymology_text="From Middle French sanction, from Latin sānctiō.",
        synonyms=[{"word": "approval"}, {"word": "Thesaurus:approval"}],
    ),
    word(
        "sanction",
        "verb",
        sense("To give official approval to.", tags=["transitive"]),
        forms=forms(
            ("sanctions", "present singular third-person"),
            ("sanctioning", "participle present"),
            ("sanctioned", "participle past"),
            ("sanctioned", "past"),
        ),
        etymology_text="From Middle French sanction, from Latin sānctiō.",
    ),
    word(
        "trull",
        "noun",
        sense(
            "A female prostitute.",
            tags=["archaic"],
            examples=[{"text": "With some nasty trull or other?", "ref": "1749, Henry Fielding, Tom Jones:"}],
        ),
        etymology_text="From Old French troller.",
        forms=forms(("trulls", "plural")),
    ),
    word(
        "trull",
        "noun",
        sense(
            "A set of three trump cards in some Tarock games.",
            topics=["card-games", "games"],
            synonyms=[{"word": f"trump{n}", "source": "Thesaurus:trump"} for n in range(20)]
            + [{"word": "tiers", "source": "Thesaurus:triple"}],
        ),
        etymology_text="From French tous les trois.",
        forms=forms(("trulls", "plural")),
    ),
    word("fight", "verb", sense("To contend in battle."), forms=forms(("fought", "past"))),
    word(
        "fighting",
        "noun",
        sense(
            "The act of contending; violence.",
            examples=[{"text": "The fighting trulls of the town.", "ref": "1890, A Writer:", "type": "quotation"}],
        ),
    ),
    word("fighting", "verb", of("fight", "present participle of fight", "participle present", kind="form")),
    word("fightin'", "verb", of("fighting", "Pronunciation spelling of fighting.", "pronunciation-spelling")),
    word(
        "over",
        "adj",
        sense("Finished."),
        sense("Finished.", "Of a flower: wilting."),
        forms=forms(("o'er", "alternative")),
    ),
    word("over", "prep", sense("Above; higher than."), forms=forms(("o'er", "alternative"))),
    word("o'er", "prep", of("over", "Contraction of over", "contraction literary")),
    word("bone", "noun", sense("A part of a skeleton."), forms=forms(("bones", "plural"), ("bane", "alternative"))),
    word("Banes", "noun", of("Bane", "plural of Bane", "plural", kind="form")),
    word("Saw", "noun", sense("A horror film.")),
    word("white", "adj", sense("Of the colour of snow."), forms=forms(("whiter", "comparative"))),
    word("sea-green", "adj", sense("Of a bluish green.")),
    word("see", "verb", sense("To perceive with the eyes."), forms=forms(("saw", "past"))),
    word("saw", "noun", sense("A tool with a toothed blade.", "Such a tool with a fine blade.")),
    word("saw", "verb", of("see", "simple past of see", "past", kind="form")),
    word("Faulkner", "name", sense("A surname originating as an occupation."), sense("A town in Maryland.")),
    word("Lethe", "name", sense("The river of forgetfulness in Hades."), sense("A female given name.")),
    word("NHS", "name", of("National Health Service", "Initialism of National Health Service.", "initialism")),
    word("-ness", "suffix", sense("Added to an adjective to make a noun.")),
    {"word": "chose", "pos": "noun", "lang_code": "fr", "senses": [{"glosses": ["thing"]}]},
]

RUSSIAN: list[dict[str, Any]] = [
    {"word": "trull", "lang_code": "en", "pos": "noun", "senses": [{"glosses": ["шлюха, потаскуха"]}]},
    {"word": "Trull", "lang_code": "en", "pos": "name", "senses": [{"glosses": ["английская фамилия"]}]},
    {"word": "кость", "lang_code": "ru", "pos": "noun", "translations": [{"lang_code": "en", "word": "bone"}]},
]

WIKDICT: dict[str, list[tuple[str | None, str, str, float, int]]] = {
    "en-ru": [("eng/sanction__Verb__1", "sanction", "санкционировать", 40.0, 1)],
    "ru-en": [("rus/белый__прил__1", "белый", "white", 20.0, 1)],
}


def paragraph(body: str, source: str = "1913 Webster") -> str:
    return f"<p>{body}<br/\n[<source>{source}</source>]</p>\n\n"


WEBSTER = "".join(
    [
        paragraph(
            '<ent>Sanction</ent><br/\n<hw>Sanc"tion</hw> <pos>n.</pos> <ety>[L. <ets>sanctio</ets>]</ety>'
            " <sn>1.</sn> <def>Solemn ratification; the act of a superior.</def>"
            " <q><ldquo/The strictest professors gave it their sanction.<rdquo/</q> <rj><qau>Macaulay.</qau></rj>"
        ),
        paragraph("<def>A thing from WordNet.</def>", "WordNet 1.5"),
        paragraph(
            "<syn><b>Syn.</b> -- Ratification; authorization; countenance.</syn>"
            "<usage> -- <er>Sanction</er>, <er>Trull</er>. <xex>Sanction</xex> is not the other.</usage>"
        ),
        paragraph(
            "<ent>Trull</ent><br/\n<hw>Trull</hw> <pos>n.</pos> <mark>[Obs.]</mark> <def>A drab; a strumpet.</def>"
        ),
        paragraph(
            '<ent>Fuliginous</ent><br/\n<hw>Fu*lig"i*nous</hw> <pos>a.</pos> <def>Pertaining to soot; d<ae/mon<eacute/.</def>'
            " <q>Fuliginous clouds of white.</q> <rj><qau>Shak.</qau></rj>"
            "<usage> -- <er>Fuliginous</er>, <er>Bone</er>. One is black.</usage>"
        ),
        paragraph("<ent>Sanctioned</ent><br/\n<pos>p. p.</pos> <def>of Sanction.</def>"),
    ]
)


def write_gcide(path: Path, content: str) -> None:
    data = content.encode("ascii")
    with tarfile.open(path, "w:xz") as archive:
        member = tarfile.TarInfo("gcide-0.54/CIDE.S")
        member.size = len(data)
        archive.addfile(member, io.BytesIO(data))


FREQUENCY = ["over 900", "see 800", "saw 700", "white 600", "bone 500", "fighting 400", "sanction 30"]


def write_sources(folder: Path) -> EnglishSources:
    sources = EnglishSources(folder)
    write_jsonl(sources.english, ENGLISH)
    write_jsonl(sources.russian, RUSSIAN)
    write_gcide(sources.webster, WEBSTER)
    for pair, rows in WIKDICT.items():
        write_wikdict(sources.wikdict(pair), rows)
    sources.frequency.write_text("\n".join(FREQUENCY) + "\n", encoding="utf-8")
    return sources


class EnglishCase(TestCase):
    """The English dictionary built from the sources above, once per class."""

    databases = {"default", DATABASE}
    report: Report

    @classmethod
    def setUpTestData(cls) -> None:
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.report = build(write_sources(Path(folder.name)), say=lambda _: None)
