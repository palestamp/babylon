"""How words are compared: a search key folds case, accents and Russian stress marks, so `Één`, `een` and `EEN` meet,
and `молоко́` finds `молоко`. The breve stays: `й` is a letter of its own, not an accented `и`."""

import re
import unicodedata

# combining marks dropped from a key: grave, acute, circumflex, tilde, macron, diaeresis (ë, ё), cedilla
_FOLDED = dict.fromkeys(map(ord, "̧̀́̂̃̄̈"))
_SPACES = re.compile(r"\s+")
_CYRILLIC = re.compile(r"[Ѐ-ӿ]")


def key(text: str) -> str:
    """The form a word is stored and looked up by."""
    folded = unicodedata.normalize("NFD", text).translate(_FOLDED)
    folded = unicodedata.normalize("NFC", folded).casefold().replace("’", "'")
    return _SPACES.sub(" ", folded).strip()


def strip_stress(text: str) -> str:
    """Russian text as it is written, without the stress marks dictionaries add (`ку́пленная` → `купленная`)."""
    return unicodedata.normalize("NFC", unicodedata.normalize("NFD", text).replace("́", "").replace("̀", ""))


def is_cyrillic(text: str) -> bool:
    return bool(_CYRILLIC.search(text))
