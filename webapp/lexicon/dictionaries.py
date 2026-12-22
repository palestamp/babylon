"""The dictionaries the app holds. Each keeps its words in a database of its own (`routers.py`; its slug is the
alias), built by `manage.py import_lexicon <slug>`, and has a volume of saved words per person. No Django here:
the router and the models' readers both import it."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Dictionary:
    slug: str  # in URLs and people's rows, and the alias of its words' database
    name: str
    language: str  # ISO 639-1 of its words
    translations: tuple[str, ...]  # the languages its meanings are shown in (`Gloss.lang`)
    searched: tuple[str, ...]  # the languages a word can be searched by besides its own (`Term.lang`)
    placeholder: str  # the search box's
    # English spelling as novels write it: a word not found is tried with its dropped g back (fightin → fighting) and
    # as a compound (bonewhite → bone + white), and a result found by another spelling says which
    guesses: bool = False


DUTCH = Dictionary(
    slug="dutch",
    name="Dutch",
    language="nl",
    translations=("en", "ru"),
    searched=("en", "ru"),
    placeholder="a Dutch, English or Russian word",
)

ENGLISH = Dictionary(
    slug="english",
    name="English",
    language="en",
    translations=("en", "ru"),  # "en" are its definitions
    searched=("ru",),
    placeholder="an English or Russian word",
    guesses=True,
)

DICTIONARIES = {dictionary.slug: dictionary for dictionary in (DUTCH, ENGLISH)}
