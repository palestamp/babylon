from dataclasses import dataclass
import dataclasses
import logging
import typing as t

logger = logging.getLogger(__name__)


@dataclass
class BookInfo:
    isbn: t.Optional[str] = None
    title: t.Optional[str] = None
    description: t.Optional[str] = None
    author: t.Optional[str] = None
    publisher: t.Optional[str] = None
    publish_year: t.Optional[int] = None
    first_publish_year: t.Optional[int] = None
    language_code: t.Optional[str] = None
    number_of_pages: t.Optional[int] = None
    goodreads_id: t.Optional[str] = None
    image_link: t.Optional[str] = None

    def merge_fields_if_none(self, other: t.Self) -> t.Self:
        s = self.as_dict()
        o = other.as_dict()

        for k, v in s.items():
            if not v:
                s[k] = o.get(k, None)

        return self.__class__(**s)

    def as_dict(self) -> dict[str, t.Any]:
        return dataclasses.asdict(self)


# ISO 639-1 codes by lowercase English name, ISO 639-2 (B and T) and 639-3 code.
_LANGUAGES: dict[str, tuple[str, ...]] = {
    "ar": ("arabic", "ara"),
    "be": ("belarusian", "bel"),
    "bg": ("bulgarian", "bul"),
    "bn": ("bengali", "bangla", "ben"),
    "cs": ("czech", "cze", "ces"),
    "da": ("danish", "dan"),
    "de": ("german", "ger", "deu"),
    "el": ("greek", "modern greek", "gre", "ell"),
    "en": ("english", "eng"),
    "es": ("spanish", "castilian", "spa"),
    "et": ("estonian", "est"),
    "fa": ("persian", "farsi", "per", "fas"),
    "fi": ("finnish", "fin"),
    "fr": ("french", "fre", "fra"),
    "he": ("hebrew", "heb"),
    "hi": ("hindi", "hin"),
    "hr": ("croatian", "hrv"),
    "hu": ("hungarian", "hun"),
    "hy": ("armenian", "arm", "hye"),
    "id": ("indonesian", "ind"),
    "is": ("icelandic", "ice", "isl"),
    "it": ("italian", "ita"),
    "ja": ("japanese", "jpn"),
    "ka": ("georgian", "geo", "kat"),
    "ko": ("korean", "kor"),
    "la": ("latin", "lat"),
    "lt": ("lithuanian", "lit"),
    "lv": ("latvian", "lav"),
    "nl": ("dutch", "flemish", "dut", "nld"),
    "no": ("norwegian", "nor"),
    "pl": ("polish", "pol"),
    "pt": ("portuguese", "por"),
    "ro": ("romanian", "rum", "ron"),
    "ru": ("russian", "rus"),
    "sk": ("slovak", "slo", "slk"),
    "sl": ("slovenian", "slovene", "slv"),
    "sr": ("serbian", "srp"),
    "sv": ("swedish", "swe"),
    "tr": ("turkish", "tur"),
    "uk": ("ukrainian", "ukr"),
    "vi": ("vietnamese", "vie"),
    "zh": ("chinese", "chi", "zho"),
}

_LANGUAGE_LOOKUP = {alias: code for code, aliases in _LANGUAGES.items() for alias in aliases}
_LANGUAGE_LOOKUP.update({code: code for code in _LANGUAGES})


def to_language_code(s: str | None) -> str | None:
    """Map a language name, ISO 639-1/2/3 code or Open Library key to ISO 639-1.

    Unknown values give None (and are logged), never the raw input.
    """
    if not s:
        return None
    value = s.strip().lower().rsplit("/", 1)[-1]  # "/languages/fre" -> "fre"
    code = _LANGUAGE_LOOKUP.get(value)
    if code is None:
        logger.warning("Unknown language %r, dropping it", s)
    return code


class ParseError(Exception):
    """A remote response did not have the shape we expected."""
