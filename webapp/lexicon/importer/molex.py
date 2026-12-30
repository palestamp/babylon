"""GiGaNT-Molex (Instituut voor de Nederlandse Taal): a hand-checked lexicon of contemporary Dutch, 223,000 lemmas
and 751,000 word forms. Its licence is the INT's own, non-commercial, and it is downloaded by hand after logging in at
https://taalmaterialen.ivdnt.org/download/gigant-molex/, so the import uses it only when the zip is there
(`import_lexicon dutch --molex`, or any `*Molex*.zip` in the sources folder) and it is never committed or shipped.

The release zip (`GiGaNT-Molex_2.0.zip`) holds `Data/molex_<date>.tsv.zip`, a zip of its own with the TSV. Each line
is one word form: lemma id, lemma (sometimes with a trailing space), the lemma's part of speech with its features
(`NOU-C(gender=n,number=sg)`, `gender=m/f`, ...), form id, the form, the form's own tag (`VRB(tense=pres,PA=1,...)`).
The article comes from the lemma's gender."""

import csv
import io
import re
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import IO

from .nouns import MolexNoun
from .wiktionary import article_of

_POS = {"NOU-C": "noun", "NOU-P": "name", "VRB": "verb", "AA": "adj", "ADV": "adv"}
_GENDER = re.compile(r"gender=([a-z|,/]+)")
_GENDER_ARTICLE = {"m": "de", "f": "de", "c": "de", "n": "het"}


class MolexFormatError(ValueError):
    """The file isn't laid out as this reader expects (another release?)."""


@dataclass
class MolexLemma:
    lemma: str
    pos: str
    articles: set[str] = field(default_factory=set)
    forms: dict[str, str] = field(default_factory=dict)  # form -> its part-of-speech tag
    nouns: dict[str, MolexNoun] = field(default_factory=dict)  # by lemma id: words only spelt alike are apart

    @property
    def article(self) -> str:
        return article_of(self.articles)


def _tsv(raw: IO[bytes]) -> Iterator[list[str]]:
    yield from csv.reader(io.TextIOWrapper(raw, encoding="utf-8"), delimiter="\t", quoting=csv.QUOTE_NONE)


def _zipped(archive: zipfile.ZipFile, name: str) -> Iterator[list[str]]:
    """The rows of the TSV files in `archive`, looking into the zips inside it (the release nests the TSV in one)."""
    found = False
    for member in archive.namelist():
        if member.startswith("__MACOSX") or member.endswith("/"):
            continue
        if member.endswith(".tsv"):
            found = True
            with archive.open(member) as raw:
                yield from _tsv(raw)
        elif member.endswith(".tsv.zip"):
            found = True
            with archive.open(member) as raw, zipfile.ZipFile(io.BytesIO(raw.read())) as inner:
                yield from _zipped(inner, member)
    if not found:
        raise MolexFormatError(f"{name} holds no .tsv file")


def _rows(path: Path) -> Iterator[list[str]]:
    if path.suffix == ".zip":
        with zipfile.ZipFile(path) as archive:
            yield from _zipped(archive, path.name)
    else:
        with path.open(encoding="utf-8") as f:
            yield from csv.reader(f, delimiter="\t", quoting=csv.QUOTE_NONE)


def read(path: Path) -> list[MolexLemma]:
    """Every noun, verb, adjective, adverb and name of the lexicon, with its article and forms."""
    lemmas: dict[tuple[str, str], MolexLemma] = {}
    seen = 0
    for row in _rows(path):
        if len(row) < 5:
            continue
        lemma, tag, form = row[1].strip(), row[2].strip(), row[4].strip()
        form_tag = row[5].strip() if len(row) > 5 else tag
        pos = _POS.get(tag.split("(", 1)[0])
        if not pos or not lemma or " " in lemma:  # separable verbs as "bel op" and collocations are left out
            continue
        seen += 1
        item = lemmas.setdefault((lemma, pos), MolexLemma(lemma, pos))
        noun = item.nouns.setdefault(row[0], MolexNoun()) if pos == "noun" else None
        if noun and "number=pl" not in tag:
            match = _GENDER.search(tag)
            if match:
                genders = re.split(r"[|,/]", match.group(1))
                noun.articles.update(_GENDER_ARTICLE[g] for g in genders if g in _GENDER_ARTICLE)
                item.articles |= noun.articles
        if form and form != lemma:
            item.forms.setdefault(form, form_tag)
            if noun:
                noun.forms.add(form)
    if not seen:
        raise MolexFormatError(f"no lemma read from {path.name}: expected lemma, POS and form in columns 2, 3 and 5")
    return list(lemmas.values())
