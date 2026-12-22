"""Webster's Revised Unabridged Dictionary (1913), as GCIDE (https://gcide.gnu.org.ua; GPL, downloaded at import and
never shipped): the `CIDE.A` … `CIDE.Z` files of its archive, ASCII with SGML-like tags and its own names for other
characters (`<eacute/`). An entry is a run of `<p>` paragraphs: the first names the headword (`<ent>`), those after it
add meanings, quotations, synonyms and, for words often confused, a note on their use. Only what comes from the 1913
text is read (GCIDE adds WordNet's and its editors' own)."""

import re
import tarfile
import unicodedata
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

_COMBINING = {
    "acute": "\u0301",
    "grave": "\u0300",
    "cir": "\u0302",
    "um": "\u0308",
    "mac": "\u0304",
    "cr": "\u0306",
    "til": "\u0303",
    "ced": "\u0327",
    "ring": "\u030a",
    "dot": "\u0307",
}
_NAMED = {
    "ae": "æ",
    "AE": "Æ",
    "oe": "œ",
    "OE": "Œ",
    "edh": "ð",
    "thorn": "þ",
    "yogh": "ȝ",
    "br": " ",
    "ldquo": "“",
    "rdquo": "”",
    "lsquo": "‘",
    "rsquo": "’",
    "deg": "°",
    "sect": "§",
    "prime": "′",
    "dprime": "″",
    "frac12": "½",
    "frac14": "¼",
    "root": "√",
    "aemac": "ǣ",
    "oomac": "o\u035eo",
    "oocr": "o\u035do",
}
_ACCENTED = re.compile(r"([A-Za-z])(acute|grave|cir|um|mac|cr|til|ced|ring|dot)")
_PLAIN = re.compile(r"([A-Za-z])(sl|it|sdot)")  # a letter in a style, or with a mark there is no character for
_ENTITY = re.compile(r"<([A-Za-z0-9?_\"]+)/(?![A-Za-z]*>)")
_ESCAPE = re.compile(r"\\'[0-9a-f]{2}")
_TAG = re.compile(r"<[^<>]*>")
_SPACES = re.compile(r"\s+")
_DASH = re.compile(r"^\s*--\s*")

_POS = {"n.": "noun", "a.": "adj", "adv.": "adv", "prep.": "prep", "conj.": "conj", "interj.": "intj", "pron.": "pron"}

_PREAMBLE = re.compile(r"^\s*(?:See <er>.*?</er>[^-]*)?(?:--)?\s*")  # "See Earnest. -- "
_LEADING_WORDS = re.compile(r"(?:(?:To\s+)?<er>.*?</er>[\s.,;]*(?:and\s+|&\s+)?)+", re.DOTALL)


@dataclass
class Sense:
    text: str
    label: str = ""  # "Obs.", "Mar. Law."
    quotes: list[tuple[str, str]] = field(default_factory=list)  # (text, author)


@dataclass
class Usage:
    words: list[str]  # the words it tells apart, lowercase
    text: str


@dataclass
class Entry:
    words: list[str]  # the headword and its variants
    pos: str | None = None  # None for what isn't taken (participles)
    senses: list[Sense] = field(default_factory=list)
    synonyms: list[str] = field(default_factory=list)
    usages: list[Usage] = field(default_factory=list)


def _character(match: re.Match[str]) -> str:
    name = match[1]
    if name in _NAMED:
        return _NAMED[name]
    if accented := _ACCENTED.fullmatch(name):
        return unicodedata.normalize("NFC", accented[1] + _COMBINING[accented[2]])
    if plain := _PLAIN.fullmatch(name):
        return plain[1]
    return ""


def text_of(markup: str) -> str:
    """The text of a piece of markup: its characters decoded, its tags dropped."""
    decoded = _ENTITY.sub(_character, _ESCAPE.sub("", markup))
    return _SPACES.sub(" ", _TAG.sub("", decoded)).strip()


def part_of_speech(name: str) -> str | None:
    """Webster's `v. t.`, `n.`, `a.` as wiktextract names them."""
    if name.startswith("v."):
        return "verb"
    return _POS.get(name)


def _inside(tag: str, markup: str) -> list[str]:
    return re.findall(rf"<{tag}>(.*?)</{tag}>", markup, re.DOTALL)


def compared(usage: str) -> list[str]:
    """The words a usage note tells apart: those listed at its start (`<er>Abandon</er>, <er>Desert</er>`), or, in an
    essay that names them only as it goes, those it marks (`<xex>Massacre</xex> denotes …`)."""
    preamble = _PREAMBLE.match(usage)
    body = usage[preamble.end() :] if preamble else usage
    leading = _LEADING_WORDS.match(body)
    named = _inside("er", leading[0]) if leading else []
    if len(named) < 2:
        named += _inside("xex", body)
    words = (text_of(word).strip(" .,;:").removeprefix("To ").removeprefix("to ").lower() for word in named)
    return list(dict.fromkeys(word for word in words if word and word.count(" ") < 3))


def _quotes(paragraph: str) -> Iterator[tuple[str, str]]:
    """Each quotation with its author, who is named after it."""
    for piece in paragraph.split("<q>")[1:]:
        text, _, rest = piece.partition("</q>")
        author = _inside("qau", rest)
        if quoted := text_of(text):
            yield quoted, text_of(author[0]) if author else ""


def read_paragraph(paragraph: str, entry: Entry) -> None:
    """Add one paragraph of an entry: its meanings, quotations, synonyms and usage note."""
    body = re.sub(r"<(ety|vmorph|wordforms)>.*?</\1>", "", paragraph, flags=re.DOTALL)
    if entry.pos is None and (named := _inside("pos", body)):
        entry.pos = part_of_speech(text_of(named[0]))
    marks = [text_of(mark).strip("[]() .") for mark in _inside("mark", body) + _inside("fld", body)]
    label = ", ".join(f"{mark}." for mark in marks if mark)
    for definition in _inside("def", body):
        if text := text_of(definition):
            entry.senses.append(Sense(text, label))
    if entry.senses:
        entry.senses[-1].quotes += _quotes(body)
    for synonyms in _inside("syn", body):
        if text := _DASH.sub("", text_of(synonyms).removeprefix("Syn.").strip()):
            entry.synonyms.append(text)
    for usage in _inside("usage", body):
        if text := _DASH.sub("", text_of(usage)):
            entry.usages.append(Usage(compared(usage), text))


def _from_1913(paragraph: str) -> bool:
    return any("Webster" in source and "1913" in source for source in _inside("source", paragraph))


def parse(content: str) -> Iterator[Entry]:
    """The entries of one `CIDE` file."""
    entry: Entry | None = None
    for paragraph in _inside("p", content):
        if not _from_1913(paragraph):
            continue
        heads = [text for head in _inside("ent", paragraph) if (text := text_of(head))]
        if heads:  # a paragraph naming a headword starts an entry
            if entry:
                yield entry
            entry = Entry(heads)
        if entry:
            read_paragraph(paragraph, entry)
    if entry:
        yield entry


def read(path: Path) -> Iterator[Entry]:
    """The entries of GCIDE's archive, read where it is (nothing is unpacked to disk)."""
    with tarfile.open(path, "r:xz") as archive:
        for member in archive:
            if re.search(r"(^|/)CIDE\.[A-Z]$", member.name) and (content := archive.extractfile(member)):
                yield from parse(content.read().decode("latin-1"))
