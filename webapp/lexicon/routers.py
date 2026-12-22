"""Each dictionary's words live in a database of their own (`DATABASES[<slug>]`, `dictionaries.py`): rebuilt whole by
`import_lexicon`, never backed up, and their import doesn't hold the main database's write lock. All have the same
tables, so a query names its database (`.using(dictionary.slug)`), and related rows follow the entry they came from.
What people keep (`SavedWord`, `Lookup`, `MachineTranslation`) stays in the main database and names a word by
dictionary, lemma and part of speech, which an import never changes. No foreign key crosses two databases."""

from typing import Any

from django.db.models import Model

from .dictionaries import DICTIONARIES

LEXICON = frozenset({"entry", "gloss", "form", "note", "example", "term"})  # model names stored per dictionary


def _is_lexicon(model: type[Model] | Model) -> bool:
    """For a model or an instance; `_meta` is read through, as `request.user` is a lazy object whose type isn't User."""
    meta = model._meta
    return meta.app_label == "lexicon" and meta.model_name in LEXICON


class LexiconRouter:
    def allow_relation(self, obj1: Model, obj2: Model, **hints: Any) -> bool | None:
        if _is_lexicon(obj1) != _is_lexicon(obj2):
            return False
        return None  # two words: Django's own rule, the same database

    def allow_migrate(self, db: str, app_label: str, model_name: str | None = None, **hints: Any) -> bool | None:
        # a migration's SQL meant for the words' databases says so with `hints={"words": True}`
        words = app_label == "lexicon" and (model_name in LEXICON or bool(hints.get("words")))
        if db in DICTIONARIES:
            return words  # nothing else there: no auth, no other app's data migrations
        return False if words else None
