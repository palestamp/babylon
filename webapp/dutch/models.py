"""The dictionary: Dutch words, and what people keep of them.

The lexicon (`Entry` and its `Gloss`, `Form`, `Example`, `Term` rows) lives in the dictionary database
(`routers.py`) and is replaced whole by `import_dutch`; nothing else writes it. An entry is one Dutch lemma in one
part of speech (`lemma` + `pos` is unique and survives an import), with its article, plural, diminutive, verb class and
perfect auxiliary. Glosses are its meanings in English and Russian, forms its inflections (the conjugation, plural, ...),
terms the English and Russian words that find it.

People's own rows live in the main database and name an entry by `lemma` + `pos`: `SavedWord` (their list, later
the Anki cards) and `Lookup` (the words they opened from a search). `MachineTranslation` keeps what Google Translate said
for an entry the open sources leave without a translation, shared by everyone, so it survives an import."""

from django.conf import settings
from django.db import models


class Article(models.TextChoices):
    DE = "de"
    HET = "het"
    BOTH = "de/het"  # by meaning or region (`de/het pad`)


class Language(models.TextChoices):
    ENGLISH = "en"
    RUSSIAN = "ru"


class Entry(models.Model):
    lemma = models.CharField(max_length=200)
    key = models.CharField(max_length=200, db_index=True)  # `normalize.key(lemma)`
    pos = models.CharField(max_length=20)  # noun, verb, adj, adv, name, ... (wiktextract's names)
    article = models.CharField(max_length=6, choices=Article.choices, blank=True)  # nouns
    plural = models.CharField(max_length=200, blank=True)
    diminutive = models.CharField(max_length=200, blank=True)
    verb_class = models.CharField(max_length=40, blank=True)  # "separable strong", from Wiktionary's table
    auxiliary = models.CharField(max_length=12, blank=True)  # perfect tense: "hebben", "zijn" or "hebben/zijn"
    rank = models.PositiveIntegerField(null=True, blank=True)  # place on the frequency list, 1 the most common
    sources = models.CharField(max_length=80, blank=True)  # comma-separated, `importer.build.SOURCE_*`

    class Meta:
        default_permissions = ()
        constraints = [models.UniqueConstraint(fields=["lemma", "pos"], name="dutch_entry_lemma_pos")]

    def __str__(self) -> str:
        return f"{self.article} {self.lemma}".strip()

    @property
    def separable(self) -> bool:
        return "separable" in self.verb_class


class Gloss(models.Model):
    """A meaning in English or Russian, in the order shown."""

    entry = models.ForeignKey(Entry, on_delete=models.CASCADE, related_name="glosses")
    lang = models.CharField(max_length=2, choices=Language.choices)
    text = models.TextField()
    position = models.PositiveSmallIntegerField()
    source = models.CharField(max_length=20)

    class Meta:
        default_permissions = ()
        ordering = ["position"]
        indexes = [models.Index(fields=["entry", "lang"], name="dutch_gloss_entry_lang")]


class Form(models.Model):
    """An inflected form (`liep` of `lopen`, tags "past singular"): looked up by its key, and the conjugation table."""

    entry = models.ForeignKey(Entry, on_delete=models.CASCADE, related_name="forms")
    form = models.CharField(max_length=200)
    key = models.CharField(max_length=200, db_index=True)
    tags = models.CharField(max_length=200, blank=True)  # space-separated
    source = models.CharField(max_length=20)

    class Meta:
        default_permissions = ()
        ordering = ["id"]
        constraints = [models.UniqueConstraint(fields=["entry", "form", "tags"], name="dutch_form_unique")]

    @property
    def tag_set(self) -> frozenset[str]:
        return frozenset(self.tags.split())


class Example(models.Model):
    entry = models.ForeignKey(Entry, on_delete=models.CASCADE, related_name="examples")
    text = models.TextField()
    translation = models.TextField()  # English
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
        indexes = [models.Index(fields=["lang", "key"], name="dutch_term_lang_key")]
        constraints = [models.UniqueConstraint(fields=["entry", "lang", "key"], name="dutch_term_unique")]


class SavedWord(models.Model):
    """A word a person keeps; the Anki cards will be made from these."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="saved_words")
    lemma = models.CharField(max_length=200)
    pos = models.CharField(max_length=20)
    note = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        permissions = [("open_dutch", "Can open Dutch")]
        constraints = [models.UniqueConstraint(fields=["user", "lemma", "pos"], name="dutch_saved_once")]


class Lookup(models.Model):
    """A word a person opened from the search results, latest first; opening it from a search again moves it up."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="lookups")
    lemma = models.CharField(max_length=200)
    pos = models.CharField(max_length=20)
    looked_up_at = models.DateTimeField()

    class Meta:
        ordering = ["-looked_up_at", "-id"]
        constraints = [models.UniqueConstraint(fields=["user", "lemma", "pos"], name="dutch_lookup_once")]


class MachineTranslation(models.Model):
    """What Google Translate gave for an entry, shown with its attribution."""

    lemma = models.CharField(max_length=200)
    pos = models.CharField(max_length=20)
    lang = models.CharField(max_length=2, choices=Language.choices)
    text = models.CharField(max_length=500)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["lemma", "pos", "lang"], name="dutch_machine_translation_once")]
