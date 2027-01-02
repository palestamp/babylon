"""A word's page, and what a person keeps: saved words and the ones they looked up."""

from collections.abc import Collection
from dataclasses import dataclass

from django.contrib.auth.models import User
from django.core.paginator import Page, Paginator
from django.db import transaction
from django.db.models import Count, Exists, OuterRef, Q, QuerySet
from django.http import Http404
from django.utils import timezone

from ..dictionaries import DICTIONARIES, DUTCH, ENGLISH, Dictionary
from ..models import (
    UNSURE,
    Article,
    Entry,
    Example,
    Form,
    Gloss,
    Language,
    Lookup,
    Note,
    NoteKind,
    SavedWord,
)
from ..normalize import key
from . import conjugation, google, senses
from .quotations import Seen, seen_in
from .search import Found, Results, entry_ids, sure_or_unsure, with_glosses

LOOKUPS_KEPT = 100  # per person and dictionary
RECENT_SHOWN = 15
LONG_ENTRY = 8  # more meanings than this, and the page starts compact
LONG_QUOTATION = 250  # characters with its source: longer, and it starts folded away
LINKS_FROM = 3  # sections after the meanings, for a shorter entry to list them at the top
SAVED_SHOWN = 30  # saved words on a page
DUE, NOTED = "due", "notes"  # what the saved page can be narrowed to
NOTE_LENGTH = 2000
# the principal parts an English word's page lists, by the exact tags its forms carry
ENGLISH_PARTS = (
    ("plural", "plural"),
    ("past", "past"),
    ("past participle", "participle past"),
    ("present participle", "participle present"),
    ("comparative", "comparative"),
    ("superlative", "superlative"),
)
# the forms "Seen in" looks for besides the word: its own inflections
INFLECTIONS = frozenset(frozenset(tags.split()) for _, tags in ENGLISH_PARTS) | {
    frozenset({"present", "singular", "third-person"})
}
SPELLING_TAGS = frozenset({"alternative", "pronunciation-spelling", "contraction"})  # forms that are spellings
SPELLINGS_SHOWN = 8


@dataclass
class Meaning:
    """An English definition with its quotations: the first short one shown, the rest folded away; of an entry with many
    meanings, all of them, so that the meanings can be read down the page."""

    gloss: Gloss
    quote: Example | None
    more: list[Example]


@dataclass
class Definition:
    """A meaning as Webster gave it, with the authors it quoted."""

    note: Note
    quotes: list[Example]


@dataclass
class Detail:
    entry: Entry
    english: list[Gloss]  # trusted
    russian: list[Gloss]
    unsure_english: list[Gloss]
    unsure_russian: list[Gloss]
    examples: list[Example]
    table: conjugation.Table | None
    adjective: dict[str, str]  # inflected, comparative, superlative
    machine: dict[str, str]  # lang -> what Google Translate gave
    others: list[Entry]  # the same word in another part of speech
    meanings: list[Meaning]  # the English ones, with the examples that belong to each
    parts: list[tuple[str, str]]  # ("past", "sanctioned")
    spellings: list[str]  # other ways it is written
    webster: list[Definition]
    synonym_lines: list[Note]  # Webster's
    usages: list[Note]  # how the word differs from those near it
    seen: list[Seen]  # the word in quotations given for other words
    links: list[tuple[str, str]]  # the sections after the meanings, (id, name), where the page is long enough for it
    kept: SavedWord | None = None  # the person's own, if they saved it
    chosen: Gloss | None = None  # the meaning they review it by

    @property
    def either_article(self) -> bool:
        """Whether every meaning of a Dutch noun is known to take both articles (de or het idee)."""
        return bool(self.english) and all(gloss.article == Article.BOTH for gloss in self.english)

    @property
    def folds(self) -> int:
        """How many meanings have quotations folded away."""
        return sum(bool(meaning.more) for meaning in self.meanings)


def commonness(rank: int | None) -> str:
    """How common a word is, from its place on the frequency list (the 50,000 words of film subtitles)."""
    if rank is None:
        return "rare"
    if rank <= 3000:
        return "very common"
    return "common" if rank <= 12000 else "less common"


def _first(forms: list[tuple[str, frozenset[str]]], tags: str) -> str:
    wanted = frozenset(tags.split())
    return next((form for form, have in forms if have == wanted), "")


def _long(quote: Example) -> bool:
    return len(quote.text) + len(quote.ref) > LONG_QUOTATION


def detail(dictionary: Dictionary, user: User, lemma: str, pos: str) -> Detail:
    database = dictionary.slug
    entry = (
        Entry.objects.using(database)
        .filter(lemma=lemma, pos=pos)
        .prefetch_related("glosses", "examples", "forms")
        .first()
    )
    if entry is None:
        raise Http404("no such word")
    glosses = list(entry.glosses.all())
    forms = [(f.form, f.tag_set) for f in entry.forms.all()]
    table = None
    if entry.pos == "verb" and dictionary == DUTCH:
        pairs = [(f.form, f.tags) for f in entry.forms.all()]
        table = conjugation.build(entry.lemma, pairs, entry.auxiliary, separable=entry.separable)
        if table is None and not entry.separable:
            table = conjugation.generate(entry.lemma, entry.auxiliary)
    adjective = {}
    if entry.pos == "adj":
        adjective = {
            "inflected": _first(forms, "definite positive"),
            "comparative": _first(forms, "comparative"),
            "superlative": _first(forms, "superlative"),
        }
    examples = list(entry.examples.all())
    english, unsure_english = sure_or_unsure(glosses, Language.ENGLISH)
    russian, unsure_russian = sure_or_unsure(glosses, Language.RUSSIAN)
    by_meaning: dict[int, list[Example]] = {}
    for example in examples:
        if example.gloss_id is not None:
            by_meaning.setdefault(example.gloss_id, []).append(example)
    meanings = []
    for gloss in english:
        quotes = by_meaning.get(gloss.pk, [])
        short = None if len(english) > LONG_ENTRY else next((q for q in quotes if not _long(q)), None)
        meanings.append(Meaning(gloss, short, [quote for quote in quotes if quote is not short]))
    notes = list(entry.notes.all()) if dictionary == ENGLISH else []
    quoted: dict[int, list[Example]] = {}
    for example in examples:
        if example.note_id is not None:
            quoted.setdefault(example.note_id, []).append(example)
    parts, spellings, seen = [], [], []
    if dictionary == ENGLISH:
        own = [(f.form, f.tag_set) for f in entry.forms.all() if f.source != Form.SPELLING]  # its own inflections
        for name, tags in ENGLISH_PARTS:
            wanted = frozenset(tags.split())
            written = dict.fromkeys(form for form, have in own if have == wanted)
            if written:
                parts.append((name, ", ".join(written)))
        spellings = list(dict.fromkeys(form for form, have in forms if have & SPELLING_TAGS and form != entry.lemma))
        seen = seen_in(database, entry.key, [entry.lemma, *(form for form, have in own if have in INFLECTIONS)])
    machine = google.stored(dictionary, lemma, pos)
    others = list(Entry.objects.using(database).filter(lemma=lemma).exclude(pos=pos).order_by("pos"))
    webster = [Definition(n, quoted.get(n.pk, [])) for n in notes if n.kind == NoteKind.SENSE]
    synonym_lines = [n for n in notes if n.kind == NoteKind.SYNONYMS]
    usages = [n for n in notes if n.kind == NoteKind.USAGE]
    sections = {
        ("russian", "Russian"): russian or unsure_russian or Language.RUSSIAN in machine,
        ("conjugation", "conjugation"): table,
        ("examples", "examples"): dictionary == DUTCH and examples,
        ("synonyms", "synonyms"): dictionary == ENGLISH and (entry.synonym_list or synonym_lines),
        ("usage", "usage"): usages,
        ("webster", "Webster"): webster,
        ("etymology", "etymology"): dictionary == ENGLISH and entry.etymology,
        ("seen", "seen in"): seen,
    }
    kept = saved_row(dictionary, user, lemma, pos).first()
    links = [section for section, there in sections.items() if there]
    return Detail(
        entry=entry,
        english=english,
        russian=russian,
        unsure_english=unsure_english,
        unsure_russian=unsure_russian,
        examples=examples,
        meanings=meanings,
        parts=parts,
        spellings=spellings[:SPELLINGS_SHOWN],
        webster=webster,
        synonym_lines=synonym_lines,
        usages=usages,
        seen=seen,
        links=links if len(english) > LONG_ENTRY or len(links) >= LINKS_FROM else [],
        table=table,
        adjective={name: form for name, form in adjective.items() if form},
        machine=machine,
        others=others,
        kept=kept,
        chosen=senses.match(kept, english),
    )


def saved_row(dictionary: Dictionary, user: User, lemma: str, pos: str) -> QuerySet[SavedWord]:
    return SavedWord.objects.filter(user=user, dictionary=dictionary.slug, lemma=lemma, pos=pos)


class Changed(Exception):
    """The saved word isn't as the page showed it (another tab or device): nothing was written."""


def answerable(dictionary: Dictionary, lemma: str, pos: str) -> bool:
    """Whether a review of the word has an answer to show besides a person's note: an article to know, a trusted
    meaning, or what Google gave."""
    entry = Entry.objects.using(dictionary.slug).filter(lemma=lemma, pos=pos)
    return entry.filter(Q(article__gt="") | Exists(trusted(dictionary).filter(entry=OuterRef("pk")))).exists() or bool(
        google.stored(dictionary, lemma, pos)
    )


def trusted(dictionary: Dictionary) -> QuerySet[Gloss]:
    return Gloss.objects.using(dictionary.slug).exclude(evidence__in=UNSURE)


def needs_cue(dictionary: Dictionary, kept: SavedWord | None) -> bool:
    """Whether a saved word waits, paused, for a note: there is nothing else to review it by."""
    return kept is not None and kept.paused and not kept.note and not answerable(dictionary, kept.lemma, kept.pos)


def mark_saved(dictionary: Dictionary, user: User, results: Results) -> None:
    """Say on each result where it is listed, whether the person saved it, and if so whether it waits for a note
    (`needs_cue`, for all of them at once)."""
    shown: dict[int, Found] = {}
    for section, listed in results.sections.items():
        for found in listed:
            shown[found.entry.pk] = found
            found.rows.append(f"{section}-{found.entry.pk}")
    if not shown:
        return
    lemmas = {found.entry.lemma for found in shown.values()}
    rows = SavedWord.objects.filter(user=user, dictionary=dictionary.slug, lemma__in=lemmas)
    saved = {(word.lemma, word.pos): word for word in rows}
    waiting = []
    for found in shown.values():
        found.kept = saved.get((found.entry.lemma, found.entry.pos))
        answered = found.entry.article or found.english or found.russian
        if found.kept and found.kept.paused and not found.kept.note and not answered:
            waiting.append(found)
    if waiting:
        translated = google.translated(dictionary, (found.entry.lemma for found in waiting))
        for found in waiting:
            found.needs_cue = (found.entry.lemma, found.entry.pos) not in translated


def save_word(dictionary: Dictionary, user: User, lemma: str, pos: str) -> SavedWord:
    """Save the word; one without an answer starts paused, until it has a note (`set_note`). Saved already, it stays
    as it is, note, schedule and all (also one an import dropped)."""
    with transaction.atomic():
        kept = saved_row(dictionary, user, lemma, pos).first()
        if kept is None:
            if not Entry.objects.using(dictionary.slug).filter(lemma=lemma, pos=pos).exists():
                raise Http404("no such word")
            paused = not answerable(dictionary, lemma, pos)
            kept = SavedWord.objects.create(user=user, dictionary=dictionary.slug, lemma=lemma, pos=pos, paused=paused)
        return kept


def set_paused(dictionary: Dictionary, user: User, pk: int, paused: bool) -> None:
    """Pause or resume a saved word's review: said as wanted, not toggled, so a repeat changes nothing. One that needs
    a note first stays paused."""
    with transaction.atomic():
        kept = SavedWord.objects.filter(pk=pk, user=user, dictionary=dictionary.slug).first()
        if kept is None or kept.paused == paused or needs_cue(dictionary, kept):
            return
        kept.paused = paused
        kept.save(update_fields=["paused"])


class NoSuchMeaning(Exception):
    """The word has no such meaning: an import changed it since the page was shown."""


def choose_sense(dictionary: Dictionary, user: User, lemma: str, pos: str, digest: str) -> SavedWord | None:
    """Review the word by the meaning named (`Gloss.digest`), saving the word if it wasn't; "": by its first ones
    again. Its schedule and history go on as they were."""
    gloss = None
    if digest:
        gloss = next((one for one in senses.meanings(dictionary, lemma, pos) if one.digest == digest), None)
        if gloss is None:
            raise NoSuchMeaning
    with transaction.atomic():
        kept = save_word(dictionary, user, lemma, pos) if gloss else saved_row(dictionary, user, lemma, pos).first()
        if kept is not None:
            kept.sense_text = gloss.text if gloss else ""
            kept.sense_labels = gloss.labels if gloss else ""
            kept.sense_source = gloss.source if gloss else ""
            kept.save(update_fields=["sense_text", "sense_labels", "sense_source"])
        return kept


def forget_word(dictionary: Dictionary, user: User, pk: int, version: str) -> None:
    """Forget a saved word, with its note and history, as long as they are what the page showed (`version`). One
    forgotten already is left at that; saved again, it has another pk."""
    with transaction.atomic():
        kept = SavedWord.objects.filter(pk=pk, user=user, dictionary=dictionary.slug).first()
        if kept is None:
            return
        if kept.version != version:
            raise Changed
        kept.delete()


def tidy_note(note: str) -> str:
    return note.replace("\r\n", "\n").strip()[:NOTE_LENGTH]


def set_note(dictionary: Dictionary, user: User, lemma: str, pos: str, note: str, seen: str) -> SavedWord:
    """Write the person's note on a word they saved, over the one the page showed (`seen`, its `note_version`). The
    first note on a word that waited for one brings it into review."""
    note = tidy_note(note)
    with transaction.atomic():
        kept = saved_row(dictionary, user, lemma, pos).first()
        if kept is None:
            raise Changed
        if kept.note != note:
            if kept.note_version != seen:
                raise Changed
            if note and needs_cue(dictionary, kept):
                kept.paused = False
            kept.note = note
            kept.save(update_fields=["note", "paused"])
        return kept


@dataclass
class Saved:
    word: SavedWord
    found: Found | None  # None if an import dropped the word

    @property
    def sense(self) -> senses.Sense | None:
        """The meaning it is reviewed by, if one was chosen."""
        return senses.sense(self.word, self.found.entry.glosses.all()) if self.found else None


@dataclass
class Shelf:
    """A page of a volume, as it is looked through."""

    page: Page[int]  # of the words' pks
    words: list[Saved]


def saved(dictionary: Dictionary, user: User, *, text: str, show: str, page: str, due: Collection[int]) -> Shelf:
    """A page of the person's volume of one dictionary, latest first: the words that hold `text` in their lemma or
    note and, by `show`, those `due` (the review's own list) or with a note. The names and notes are compared here,
    not in SQL: SQLite folds the case of Latin letters only. Only the page's own words are read whole."""
    volume = SavedWord.objects.filter(user=user, dictionary=dictionary.slug)
    if show == NOTED:
        volume = volume.exclude(note="")
    sought = key(text)
    if sought:
        pks = [pk for pk, *said in volume.values_list("pk", "lemma", "note") if any(sought in key(one) for one in said)]
    else:
        pks = list(volume.values_list("pk", flat=True))
    if show == DUE:
        pks = [pk for pk in pks if pk in due]
    shown = Paginator(pks, SAVED_SHOWN).get_page(page)
    rows = SavedWord.objects.in_bulk(list(shown))
    words = [rows[pk] for pk in shown if pk in rows]
    ids = entry_ids(dictionary.slug, ((word.lemma, word.pos) for word in words))
    found = with_glosses(dictionary.slug, list(ids.values()))
    return Shelf(shown, [Saved(word, found.get(ids.get((word.lemma, word.pos), 0))) for word in words])


@dataclass
class Volume:
    dictionary: Dictionary
    count: int


def volumes(user: User) -> list[Volume]:
    """Every dictionary's volume with the number of words in it (none saved yet: 0)."""
    rows = SavedWord.objects.filter(user=user).order_by().values("dictionary").annotate(count=Count("pk"))
    counts = {row["dictionary"]: row["count"] for row in rows}
    return [Volume(dictionary, counts.get(slug, 0)) for slug, dictionary in DICTIONARIES.items()]


def record_lookup(dictionary: Dictionary, user: User, lemma: str, pos: str) -> None:
    """Remember a word opened from the search results."""
    with transaction.atomic():
        Lookup.objects.update_or_create(
            user=user, dictionary=dictionary.slug, lemma=lemma, pos=pos, defaults={"looked_up_at": timezone.now()}
        )
        own = Lookup.objects.filter(user=user, dictionary=dictionary.slug)
        Lookup.objects.filter(pk__in=list(own.values_list("pk", flat=True)[LOOKUPS_KEPT:])).delete()


def recent(dictionary: Dictionary, user: User) -> list[Lookup]:
    """The words looked up lately that the dictionary still has (an import may have dropped one)."""
    looked = list(Lookup.objects.filter(user=user, dictionary=dictionary.slug)[:LOOKUPS_KEPT])
    if not looked:
        return []
    entries = Entry.objects.using(dictionary.slug).filter(lemma__in={one.lemma for one in looked})
    there = set(entries.values_list("lemma", "pos"))
    return [one for one in looked if (one.lemma, one.pos) in there][:RECENT_SHOWN]
