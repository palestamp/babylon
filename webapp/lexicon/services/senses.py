"""The one meaning of an English word a person chose to review it by. An import replaces every meaning, so the choice is
a copy of its words (`SavedWord.sense_text`, with its labels and source), found again by what it says: never by an id
or a place in the list. Reworded or gone, the copy stays what the review asks, and the pages say that it changed."""

from collections.abc import Iterable
from dataclasses import dataclass

from ..dictionaries import ENGLISH, Dictionary
from ..models import UNSURE, Gloss, Language, SavedWord
from ..normalize import key


@dataclass
class Sense:
    """A chosen meaning as it is shown."""

    text: str
    labels: str
    gloss: Gloss | None  # the entry's, None if it no longer says this


def match(kept: SavedWord | None, glosses: Iterable[Gloss]) -> Gloss | None:
    """The chosen one of a word's meanings, whatever its place; of several that say the same, by labels and source."""
    if kept is None or not kept.sense_text:
        return None
    wanted = key(kept.sense_text)
    same = [gloss for gloss in glosses if gloss.lang == Language.ENGLISH and key(gloss.text) == wanted]
    chosen = (kept.sense_labels, kept.sense_source)
    return max(same, key=lambda gloss: (gloss.labels, gloss.source) == chosen, default=None)


def sense(kept: SavedWord, glosses: Iterable[Gloss]) -> Sense | None:
    if not kept.sense_text:
        return None
    gloss = match(kept, glosses)
    return Sense(gloss.text, gloss.labels, gloss) if gloss else Sense(kept.sense_text, kept.sense_labels, None)


def meanings(dictionary: Dictionary, lemma: str, pos: str) -> list[Gloss]:
    """The meanings of a word that one can be chosen from: English definitions only."""
    if dictionary != ENGLISH:
        return []
    glosses = Gloss.objects.using(dictionary.slug).filter(entry__lemma=lemma, entry__pos=pos, lang=Language.ENGLISH)
    return list(glosses.exclude(evidence__in=UNSURE))


def chosen(dictionary: Dictionary, kept: SavedWord | None) -> Gloss | None:
    if kept is None or not kept.sense_text:
        return None
    return match(kept, meanings(dictionary, kept.lemma, kept.pos))
