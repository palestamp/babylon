"""The dictionary's words live in a database of their own (`DATABASES["dictionary"]`): rebuilt whole by
`import_dictionary`, never backed up, and its import doesn't hold the main database's write lock. What people save
(`SavedWord`, `Lookup`) and the Google translations (`MachineTranslation`) stay in the main database, and point at a
word by its lemma and part of speech, which an import never changes. No foreign key crosses the two."""

from typing import Any

from django.db.models import Model

DATABASE = "dictionary"
LEXICON = frozenset({"entry", "gloss", "form", "example", "term"})  # model names stored in DATABASE


def _is_lexicon(model: type[Model] | Model) -> bool:
    """For a model or an instance; `_meta` is read through, as `request.user` is a lazy object whose type isn't User."""
    meta = model._meta
    return meta.app_label == "dictionary" and meta.model_name in LEXICON


class LexiconRouter:
    def db_for_read(self, model: type[Model], **hints: Any) -> str | None:
        return DATABASE if _is_lexicon(model) else None

    def db_for_write(self, model: type[Model], **hints: Any) -> str | None:
        return DATABASE if _is_lexicon(model) else None

    def allow_relation(self, obj1: Model, obj2: Model, **hints: Any) -> bool | None:
        if _is_lexicon(obj1) != _is_lexicon(obj2):
            return False
        return None

    def allow_migrate(self, db: str, app_label: str, model_name: str | None = None, **hints: Any) -> bool | None:
        lexicon = app_label == "dictionary" and model_name in LEXICON
        if db == DATABASE:
            return lexicon  # nothing else there: no auth, no other app's data migrations
        return False if lexicon else None
