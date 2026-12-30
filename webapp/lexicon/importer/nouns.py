"""Which article, plural and diminutive belong to which meanings of a Dutch noun. Wiktionary gives words that are only
spelt alike a record each (het pad, paden: a path; de pad, padden: a toad), GiGaNT-Molex a lemma each, and the
dictionary has one entry for them all: what its meanings share stays on the entry, what they don't goes to the meaning
it is known for. No Django here."""

from collections.abc import Collection
from dataclasses import dataclass, field

from .wiktionary import BOTH, article_of


@dataclass
class NounRecord:
    """One of Wiktionary's records of a noun."""

    meanings: list[tuple[int, str]]  # the position of each on the entry, and its article
    plurals: list[str] = field(default_factory=list)
    diminutives: list[str] = field(default_factory=list)
    no_plural: bool = False  # the source says it has none; without this, no plural is one not known
    no_diminutive: bool = False


@dataclass
class MolexNoun:
    """One of Molex's lemmas of a noun."""

    articles: set[str] = field(default_factory=set)
    forms: set[str] = field(default_factory=set)


@dataclass
class MeaningFacts:
    article: str = ""
    plural: str = ""
    diminutive: str = ""


@dataclass
class NounFacts:
    article: str
    plural: str  # blank if the meanings have different ones
    diminutive: str
    meanings: dict[int, MeaningFacts]  # by position, only those with something of their own


def resolve(records: list[NounRecord], molex: Collection[MolexNoun]) -> NounFacts:
    said = [article for record in records for _, article in record.meanings]
    apart = {"de", "het"} <= set(said)  # Wiktionary has a meaning for each: Molex may lack one of the words
    checked = [noun for noun in molex if noun.articles]
    article = article_of(a for noun in checked for a in noun.articles)
    if apart or not article:
        article = article_of(a for one in said if one for a in one.split("/"))
    plurals_differ = _differ([(record.plurals, record.no_plural) for record in records])
    diminutives_differ = _differ([(record.diminutives, record.no_diminutive) for record in records])
    meanings = {}
    for record in records:
        for position, own in record.meanings:
            facts = MeaningFacts()
            if article == BOTH:
                facts.article = own if apart else _checked(own, record, checked)
            if plurals_differ and record.plurals:
                facts.plural = record.plurals[0]
            if diminutives_differ and record.diminutives:
                facts.diminutive = record.diminutives[0]
            if facts != MeaningFacts():
                meanings[position] = facts
    first = records[0]
    return NounFacts(
        article=article,
        plural="" if plurals_differ else next(iter(first.plurals), ""),
        diminutive="" if diminutives_differ else next(iter(first.diminutives), ""),
        meanings=meanings,
    )


def _checked(own: str, record: NounRecord, molex: list[MolexNoun]) -> str:
    """A meaning's article where Molex has both for the word: that of the lemma with the same plural, if one has it.
    Several lemmas with both between them leave Wiktionary's; one lemma with both is a word that takes either."""
    same = [noun for noun in molex if noun.forms & set(record.plurals)] or molex
    article = article_of(a for noun in same for a in noun.articles)
    if article == BOTH and len(same) > 1:
        return own
    return article or own


def _differ(records: Collection[tuple[list[str], bool]]) -> bool:
    """Whether two records have different forms, or one has a form and another is said to have none. Of a word with
    several (weiden, weides) one in common is enough to be the same."""
    known = [set(forms) for forms, _ in records if forms]
    if any(one.isdisjoint(other) for one in known for other in known):
        return True
    return bool(known) and any(none and not forms for forms, none in records)
