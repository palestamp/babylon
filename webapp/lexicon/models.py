"""The dictionaries' words, and what people keep of them.

The words (`Entry` and its `Gloss`, `Form`, `Note`, `Example`, `Term` rows) live in each dictionary's own database
(`routers.py`, the same tables in each) and are replaced whole by `import_lexicon`; nothing else writes them. An entry
is one lemma in one part of speech (`lemma` + `pos` is unique and survives an import); the article, plural,
diminutive, verb class and perfect auxiliary are Dutch's, the pronunciation, etymology and synonyms English's. Glosses
are its meanings, examples the sentences and dated quotations that show one in use, forms its inflections (the
conjugation, plural, ...) and other spellings, terms the words of another language that find it. Notes are what a
second dictionary says of an English word, shown apart from its meanings (Webster's of 1913).

People's own rows live in the main database and name an entry by `dictionary` (a slug of `dictionaries.py`) +
`lemma` + `pos`: `SavedWord` (their volume of that dictionary, and the words they review) with its `Review`s, and
`Lookup` (the words they opened from a search). `MachineTranslation` keeps what Google Translate said for an entry the
open sources leave without a translation, shared by everyone, so it survives an import."""

import hashlib
from datetime import date, timedelta

from django.conf import settings
from django.db import models
from django.utils import timezone
from django.utils.formats import date_format
from django.utils.text import get_text_list


def tomorrow() -> date:
    """When a word saved today comes up for its first review."""
    return timezone.localdate() + timedelta(days=1)


class Article(models.TextChoices):
    DE = "de"
    HET = "het"
    BOTH = "de/het"  # by meaning (`Gloss.article`) or region


class Language(models.TextChoices):
    ENGLISH = "en"
    RUSSIAN = "ru"


class NoteKind(models.TextChoices):
    SENSE = "sense"  # a meaning as the second dictionary gives it
    SYNONYMS = "synonyms"  # its line of near words
    USAGE = "usage"  # how the word differs from those near it


class Entry(models.Model):
    lemma = models.CharField(max_length=200)
    key = models.CharField(max_length=200, db_index=True)  # `normalize.key(lemma)`
    pos = models.CharField(max_length=20)  # noun, verb, adj, adv, name, ... (wiktextract's names)
    article = models.CharField(max_length=6, choices=Article.choices, blank=True)  # nouns
    plural = models.CharField(max_length=200, blank=True)  # blank also if its meanings have different ones
    diminutive = models.CharField(max_length=200, blank=True)
    verb_class = models.CharField(max_length=40, blank=True)  # "separable strong", from Wiktionary's table
    auxiliary = models.CharField(max_length=12, blank=True)  # perfect tense: "hebben", "zijn" or "hebben/zijn"
    pronunciation = models.CharField(max_length=200, blank=True)  # IPA
    etymology = models.TextField(blank=True)
    synonyms = models.TextField(blank=True)  # one a line
    rank = models.PositiveIntegerField(null=True, blank=True)  # place on the frequency list, 1 the most common
    sources = models.CharField(max_length=80, blank=True)  # comma-separated, the importers' `SOURCE_*`

    class Meta:
        default_permissions = ()
        constraints = [models.UniqueConstraint(fields=["lemma", "pos"], name="lexicon_entry_lemma_pos")]

    def __str__(self) -> str:
        return f"{self.article} {self.lemma}".strip()

    @property
    def separable(self) -> bool:
        return "separable" in self.verb_class

    @property
    def synonym_list(self) -> list[str]:
        return self.synonyms.splitlines()


class Evidence(models.TextChoices):
    """How a translation was found. Only a direct one is trusted: the others are built from the same Wiktionaries, so
    two of them agreeing says no more than one."""

    DIRECT = "direct"  # a source gives it for this word
    REVERSE = "reverse"  # a source gives this word for it
    INFERRED = "inferred"  # WikDict's guess through other languages


UNSURE = (Evidence.REVERSE, Evidence.INFERRED)  # blank (unknown: a definition, or an older import) is trusted


class Gloss(models.Model):
    """A meaning in English or Russian, in the order shown."""

    entry = models.ForeignKey(Entry, on_delete=models.CASCADE, related_name="glosses")
    lang = models.CharField(max_length=2, choices=Language.choices)
    text = models.TextField()
    labels = models.CharField(max_length=200, blank=True)  # register and field: "archaic, Southern US", "law"
    position = models.PositiveSmallIntegerField()
    source = models.CharField(max_length=20)
    evidence = models.CharField(max_length=8, choices=Evidence.choices, blank=True)  # of a translation
    # a Dutch noun's, where its meanings don't share the entry's (`importer/nouns.py`); article: only of a de/het entry,
    # "de/het" if this meaning takes either
    article = models.CharField(max_length=6, choices=Article.choices, blank=True)
    plural = models.CharField(max_length=200, blank=True)
    diminutive = models.CharField(max_length=200, blank=True)

    class Meta:
        default_permissions = ()
        ordering = ["position"]
        indexes = [models.Index(fields=["entry", "lang"], name="lexicon_gloss_entry_lang")]

    @property
    def digest(self) -> str:
        """What it says, for a page to name it by: its id is another after an import."""
        return _digest(f"{self.text}\n{self.labels}\n{self.source}")


class Form(models.Model):
    """An inflected form (`liep` of `lopen`, tags "past singular") or another spelling: looked up by its key, and the
    conjugation table."""

    SPELLING = "wiktionary-of"  # the source of one its own page gives, as a form or spelling of the word

    entry = models.ForeignKey(Entry, on_delete=models.CASCADE, related_name="forms")
    form = models.CharField(max_length=200)
    key = models.CharField(max_length=200, db_index=True)
    tags = models.CharField(max_length=200, blank=True)  # space-separated
    source = models.CharField(max_length=20)

    class Meta:
        default_permissions = ()
        ordering = ["id"]
        constraints = [models.UniqueConstraint(fields=["entry", "form", "tags"], name="lexicon_form_unique")]

    @property
    def tag_set(self) -> frozenset[str]:
        return frozenset(self.tags.split())


class Note(models.Model):
    """What a second dictionary says of an entry, in its own order."""

    entry = models.ForeignKey(Entry, on_delete=models.CASCADE, related_name="notes")
    kind = models.CharField(max_length=10, choices=NoteKind.choices)
    text = models.TextField()
    labels = models.CharField(max_length=200, blank=True)  # "Obs.", "Naut."
    source = models.CharField(max_length=20)

    class Meta:
        default_permissions = ()
        ordering = ["id"]


class Example(models.Model):
    """A sentence showing a word in use; with `ref`, a quotation from somewhere."""

    entry = models.ForeignKey(Entry, on_delete=models.CASCADE, related_name="examples")
    gloss = models.ForeignKey(Gloss, null=True, blank=True, on_delete=models.CASCADE, related_name="examples")
    note = models.ForeignKey(Note, null=True, blank=True, on_delete=models.CASCADE, related_name="examples")
    text = models.TextField()
    translation = models.TextField(blank=True)  # English
    ref = models.TextField(blank=True)  # who wrote it, where: "1894, George du Maurier, Trilby, page 12"
    year = models.PositiveSmallIntegerField(null=True, blank=True)
    position = models.PositiveSmallIntegerField()

    class Meta:
        default_permissions = ()
        ordering = ["position"]


class Term(models.Model):
    """An English or Russian word that finds this entry (`house` → `huis`). Higher weight first."""

    entry = models.ForeignKey(Entry, on_delete=models.CASCADE, related_name="terms")
    lang = models.CharField(max_length=2, choices=Language.choices)
    key = models.CharField(max_length=200)
    weight = models.PositiveSmallIntegerField()

    class Meta:
        default_permissions = ()
        indexes = [models.Index(fields=["lang", "key"], name="lexicon_term_lang_key")]
        constraints = [models.UniqueConstraint(fields=["entry", "lang", "key"], name="lexicon_term_unique")]


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:16]


class SavedWord(models.Model):
    """A word a person keeps, in the volume of its dictionary, and reviews: it comes up from `due_on`. `stability` and
    `difficulty` are what is remembered of it (`services/memory.py`), empty until the first review. A `paused` one is
    kept without being reviewed; its dates, memory and answers stay as they were, for when it is resumed."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="saved_words")
    dictionary = models.CharField(max_length=10)
    lemma = models.CharField(max_length=200)
    pos = models.CharField(max_length=20)
    note = models.TextField(blank=True)  # theirs: where they met it
    created_at = models.DateTimeField(auto_now_add=True)
    due_on = models.DateField(default=tomorrow)
    stability = models.FloatField(null=True, blank=True)
    difficulty = models.FloatField(null=True, blank=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)  # the last answer
    paused = models.BooleanField(default=False)
    # the one meaning chosen to review it by, as it was worded then (`services/senses.py`); empty: the first ones
    sense_text = models.TextField(blank=True)
    sense_labels = models.CharField(max_length=200, blank=True)
    sense_source = models.CharField(max_length=20, blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        permissions = [("open_lexicon", "Can open Lexicon")]
        constraints = [
            models.UniqueConstraint(fields=["user", "dictionary", "lemma", "pos"], name="lexicon_saved_once")
        ]

    @property
    def note_version(self) -> str:
        """What a page's note field was filled with, so that writing over a newer note is noticed."""
        return _digest(self.note)

    @property
    def version(self) -> str:
        """What forgetting the word would delete, as a page showed it."""
        sense = f"\n{self.sense_text}" if self.sense_text else ""
        return _digest(f"{self.reviewed_at}\n{self.note}{sense}")

    @property
    def forget_warning(self) -> str:
        """What to ask before forgetting; "" if nothing is lost that saving again wouldn't bring back."""
        kept = (("note", self.note), ("chosen meaning", self.sense_text), ("review history", self.reviewed_at))
        lost = [name for name, has in kept if has]
        return f"Forget this word and its {get_text_list(lost, 'and')}?" if lost else ""

    @property
    def first_review(self) -> str:
        """When a word not reviewed yet comes up: "today" (also when overdue), "tomorrow", "on 3 January"."""
        if self.reviewed_at or self.paused:
            return ""
        days = (self.due_on - timezone.localdate()).days
        if days <= 0:
            return "today"
        return "tomorrow" if days == 1 else f"on {date_format(self.due_on, 'j F')}"


class Review(models.Model):
    """One answer about a saved word. The statistics add them up (`services/stats.py`), and another algorithm, or
    weights fitted to the person, would be computed from them."""

    word = models.ForeignKey(SavedWord, on_delete=models.CASCADE, related_name="reviews")
    answered_at = models.DateTimeField()
    knew = models.BooleanField()

    class Meta:
        default_permissions = ()
        ordering = ["id"]


class Lookup(models.Model):
    """A word a person opened from the search results, latest first; opening it from a search again moves it up."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="lookups")
    dictionary = models.CharField(max_length=10)
    lemma = models.CharField(max_length=200)
    pos = models.CharField(max_length=20)
    looked_up_at = models.DateTimeField()

    class Meta:
        ordering = ["-looked_up_at", "-id"]
        constraints = [
            models.UniqueConstraint(fields=["user", "dictionary", "lemma", "pos"], name="lexicon_lookup_once")
        ]


class MachineTranslation(models.Model):
    """What Google Translate gave for an entry, shown with its attribution."""

    dictionary = models.CharField(max_length=10)
    lemma = models.CharField(max_length=200)
    pos = models.CharField(max_length=20)
    lang = models.CharField(max_length=2, choices=Language.choices)
    text = models.CharField(max_length=500)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["dictionary", "lemma", "pos", "lang"], name="lexicon_machine_translation_once"
            )
        ]
