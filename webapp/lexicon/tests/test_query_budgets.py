"""Query-count budgets of the Lexicon pages: constant however much data there is, counted on both databases (the
dictionary's and the main one). Every page counts the words to review in its header: two queries, the names of those
due and their entries (one more for each further 1,000 due: `search.BATCH`, which keeps a query's parameters few). When a budget fails after a legitimate change, raise the ceiling and say why."""

from collections import Counter
from collections.abc import Callable
from datetime import UTC, date, datetime

from django.contrib.auth.models import Permission, User
from django.db import connections
from django.db.models.signals import post_init
from django.http.response import HttpResponseBase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from lexicon.models import Entry, Example, Form, Gloss, Language, Lookup, Note, NoteKind, Review, SavedWord, Term
from lexicon.services.words import NOTE_LENGTH
from webapp.harness import QueryBudgetCase

from .english_sources import DATABASE as ENGLISH_DATABASE
from .english_sources import EnglishCase
from .sources import DATABASE, DutchCase


class BothDatabases(QueryBudgetCase):
    """Counts the queries of the dictionary's database (`words`) with the main one's."""

    words: str
    user: User
    DUE = date(2026, 1, 1)  # a saved word to review

    def signed_in(self) -> None:
        self.client.defaults["HTTP_HOST"] = "127.0.0.1"
        self.user = User.objects.create_user("reader", password="pw")
        self.user.user_permissions.add(Permission.objects.get(codename="open_lexicon"))
        self.client.force_login(self.user)
        self.rounds = 0

    def count(self, call: Callable[[], HttpResponseBase]) -> int:
        with (
            CaptureQueriesContext(connections["default"]) as main,
            CaptureQueriesContext(connections[self.words]) as words,
        ):
            response = call()
        self.assertEqual(response.status_code, 200)
        return len(main) + len(words)


class DutchBudgets(DutchCase, BothDatabases):
    words = DATABASE

    def setUp(self) -> None:
        self.signed_in()
        # measured from the second time on: a first visit writes the session (the dictionary used last), a first lookup
        # inserts and a repeated one updates; no saved list empty, and a word due
        self.client.get(reverse("lexicon:home", args=["dutch"]))
        SavedWord.objects.create(user=self.user, dictionary="dutch", lemma="huis", pos="noun", due_on=self.DUE)
        Lookup.objects.create(
            user=self.user, dictionary="dutch", lemma="lopen", pos="verb", looked_up_at="2026-12-21T09:00Z"
        )

    def forget_twice(self, word: SavedWord) -> None:
        for day in (20, 21):
            Review.objects.create(word=word, answered_at=datetime(2026, 12, day, 9, tzinfo=UTC), knew=False)

    def grow(self, count: int) -> object:
        """Each round: a noun found by `huis` as a form, by `house` and by `дом`, with meanings; a saved word
        forgotten twice; a lookup."""
        for _ in range(count):
            self.rounds += 1
            n = self.rounds
            entry = Entry.objects.using(DATABASE).create(lemma=f"woord{n}", key=f"woord{n}", pos="noun", article="het")
            Gloss.objects.using(DATABASE).bulk_create(
                [
                    Gloss(entry=entry, lang=Language.ENGLISH, text="a house", position=0, source="t"),
                    Gloss(entry=entry, lang=Language.RUSSIAN, text="дом", position=0, source="t"),
                ]
            )
            Form.objects.using(DATABASE).create(entry=entry, form="huis", key="huis", tags="plural", source="t")
            Term.objects.using(DATABASE).bulk_create(
                [
                    Term(entry=entry, lang=Language.ENGLISH, key="house", weight=1),
                    Term(entry=entry, lang=Language.RUSSIAN, key="дом", weight=1),
                ]
            )
            word = SavedWord.objects.create(
                user=self.user, dictionary="dutch", lemma=entry.lemma, pos="noun", due_on=self.DUE
            )
            self.forget_twice(word)
            Lookup.objects.create(
                user=self.user, dictionary="dutch", lemma=entry.lemma, pos="noun", looked_up_at="2026-12-21T10:00Z"
            )
        return None

    def test_home(self) -> None:
        # session, user, lookups and which of them are still words, messages' session; is the dictionary empty; the words
        # to review and their entries
        self.assert_budget(lambda: self.client.get(reverse("lexicon:home", args=["dutch"])), 9)

    def test_a_dutch_search(self) -> None:
        # session, user; exact, forms, English terms, entries, glosses; which of them are saved; recent; empty
        self.assert_budget(lambda: self.client.get(reverse("lexicon:home", args=["dutch"]), {"q": "huis"}), 15)

    def test_a_search_read_another_way(self) -> None:
        # as a search, and the three queries of the first reading that found nothing
        self.assert_budget(lambda: self.client.get(reverse("lexicon:home", args=["dutch"]), {"q": "het huis"}), 18)

    def test_a_russian_search(self) -> None:
        self.assert_budget(lambda: self.client.get(reverse("lexicon:home", args=["dutch"]), {"q": "дом"}), 13)

    def test_a_search_finding_saved_words_that_need_a_note(self) -> None:
        # as a search, and which of those words Google translated
        def queries() -> int:
            Gloss.objects.using(DATABASE).all().delete()
            Entry.objects.using(DATABASE).update(article="")
            SavedWord.objects.update(paused=True)
            return self.count(lambda: self.client.get(reverse("lexicon:home", args=["dutch"]), {"q": "huis"}))

        before = queries()
        self.grow(6)
        self.assertEqual(before, queries())
        self.assertLessEqual(before, 16)

    def test_a_heart_pressed_in_the_results(self) -> None:
        # session, user and their permissions; the word, there already (in a transaction); the words to review and
        # their entries
        url = reverse("lexicon:save", args=["dutch", "huis", "noun"])
        data = {"intent": "save", "rows": "w-1 e-1"}
        self.assert_budget(lambda: self.client.post(url, data, headers={"HX-Request": "true"}), 9)

    def test_a_word(self) -> None:
        # session, user; the entry and its glosses, examples, forms; Google's translations; other parts; saved?
        self.assert_budget(lambda: self.client.get(reverse("lexicon:word", args=["dutch", "lopen", "verb"])), 13)

    def test_a_word_opened_from_a_search(self) -> None:
        # as a word, and the lookup saved and trimmed
        url = reverse("lexicon:word", args=["dutch", "lopen", "verb"])
        self.assert_budget(lambda: self.client.get(url, {"from": "search"}), 20)

    def test_saved_words(self) -> None:
        # session, user, messages, which words match, the page's, the volumes' counts; their entry ids, entries and
        # glosses; the words to review and their entries
        self.assert_budget(lambda: self.client.get(reverse("lexicon:saved", args=["dutch"])), 12)

    def test_a_page_reads_whole_only_the_words_it_shows(self) -> None:
        read: Counter[type] = Counter()

        def count(sender: type, **_: object) -> None:
            read[sender] += 1

        self.grow(100)
        SavedWord.objects.update(note="n" * 200)
        for page, words, most in (("home", 0, 0), ("review", 1, 3), ("saved", 30, 60)):
            with self.subTest(page=page):
                read.clear()
                for model in (SavedWord, Gloss):
                    post_init.connect(count, sender=model)
                    self.addCleanup(post_init.disconnect, count, sender=model)
                response = self.client.get(reverse(f"lexicon:{page}", args=["dutch"]))
                self.assertEqual((read[SavedWord], read[Gloss]), (words, most))
                self.assertLess(len(response.content), 100_000)

    def test_a_page_of_the_longest_notes_is_bounded(self) -> None:
        self.grow(40)
        SavedWord.objects.update(note="ж" * NOTE_LENGTH)
        response = self.client.get(reverse("lexicon:saved", args=["dutch"]))
        self.assertLess(len(response.content), 100_000 + 30 * 2 * NOTE_LENGTH)

    def test_the_review(self) -> None:
        # session, user, messages; the names of the words due and their entries, then the first word whole, its entry and
        # glosses, Google's translations
        self.assert_budget(lambda: self.client.get(reverse("lexicon:review", args=["dutch"])), 10)

    def test_the_stats(self) -> None:
        # session, user, messages; the saved words and their entries, which the header counts too; the answers; the
        # entries and glosses of the words forgotten most
        self.forget_twice(SavedWord.objects.get(lemma="huis"))
        self.assert_budget(lambda: self.client.get(reverse("lexicon:stats", args=["dutch"])), 9)

    def test_an_answer(self) -> None:
        # session, user; the word, its new schedule and the logged answer (in a transaction); then as the review
        fresh = iter(
            [
                SavedWord.objects.create(user=self.user, dictionary="dutch", lemma=lemma, pos=pos, due_on=self.DUE)
                for lemma, pos in (("lopen", "verb"), ("groot", "adj"))
            ]
        )

        def answer() -> HttpResponseBase:
            url = reverse("lexicon:answer", args=["dutch", next(fresh).pk])
            return self.client.post(url, {"knew": "1", "seen": ""}, headers={"HX-Request": "true"})

        self.assert_budget(answer, 15)


class EnglishBudgets(EnglishCase, BothDatabases):
    words = ENGLISH_DATABASE

    def setUp(self) -> None:
        self.signed_in()
        self.client.get(reverse("lexicon:home", args=["english"]))

    def grow(self, count: int) -> object:
        """Each round: a word spelt like `sanction`'s past and like both halves of `bonewhite`, with a quotation that
        holds `sanction`; a quotation, a spelling and a Webster meaning of `sanction`."""
        meaning = Gloss.objects.using(ENGLISH_DATABASE).get(
            entry__lemma="sanction", entry__pos="noun", lang=Language.ENGLISH, position=0
        )
        for _ in range(count):
            self.rounds += 1
            n = self.rounds
            entry = Entry.objects.using(ENGLISH_DATABASE).create(lemma=f"word{n}", key=f"word{n}", pos="noun")
            Gloss.objects.using(ENGLISH_DATABASE).create(
                entry=entry, lang=Language.ENGLISH, text="a thing", position=0, source="t"
            )
            Form.objects.using(ENGLISH_DATABASE).bulk_create(
                [
                    Form(entry=entry, form=form, key=form, tags="past", source="t")
                    for form in ("sanctioned", "bone", "white")
                ]
            )
            Example.objects.using(ENGLISH_DATABASE).create(
                entry_id=meaning.entry_id, gloss=meaning, text="So it was.", ref=f"1900, A, {n}", position=10 + n
            )
            Form.objects.using(ENGLISH_DATABASE).create(
                entry_id=meaning.entry_id, form=f"sanctyon{n}", key=f"sanctyon{n}", tags="alternative", source="t"
            )
            Example.objects.using(ENGLISH_DATABASE).create(
                entry=entry, text=f"No sanction {n}.", ref="1901, B", year=1901, position=0
            )
            note = Note.objects.using(ENGLISH_DATABASE).create(
                entry_id=meaning.entry_id, kind=NoteKind.SENSE, text="A thing.", source="t"
            )
            Example.objects.using(ENGLISH_DATABASE).create(
                entry_id=meaning.entry_id, note=note, text="So it is.", ref="Shak.", position=0
            )
        with connections[ENGLISH_DATABASE].cursor() as cursor:
            cursor.execute("INSERT INTO lexicon_example_fts(lexicon_example_fts) VALUES ('rebuild')")
        return None

    def test_a_search(self) -> None:
        # as a Dutch search, without the terms: English is not searched by English
        self.assert_budget(lambda: self.client.get(reverse("lexicon:home", args=["english"]), {"q": "sanctioned"}), 12)

    def test_a_search_that_guesses(self) -> None:
        # as a search, and the compound's words and forms, and the words starting with it
        self.assert_budget(lambda: self.client.get(reverse("lexicon:home", args=["english"]), {"q": "bonewhite"}), 15)

    def test_a_word(self) -> None:
        # as a Dutch word, and Webster's notes and the quotations that hold the word
        self.assert_budget(lambda: self.client.get(reverse("lexicon:word", args=["english", "sanction", "noun"])), 15)

    def test_choosing_a_meaning(self) -> None:
        # session, user; the saved word before, the meanings, the word saved with its choice (in a transaction), the
        # choice found again before and after, then the words due and their entries
        digests = iter(
            [
                gloss.digest
                for gloss in Gloss.objects.using(ENGLISH_DATABASE).filter(
                    entry__lemma="sanction", entry__pos="noun", lang=Language.ENGLISH
                )
            ]
            * 2
        )
        url = reverse("lexicon:sense", args=["english", "sanction", "noun"])
        self.client.post(url, {"sense": next(digests)})
        self.assert_budget(lambda: self.client.post(url, {"sense": next(digests)}, headers={"HX-Request": "true"}), 16)

    def test_the_review_of_a_chosen_meaning(self) -> None:
        # as the Dutch review: the choice needs no query of its own
        SavedWord.objects.create(
            user=self.user,
            dictionary="english",
            lemma="sanction",
            pos="noun",
            due_on=self.DUE,
            sense_text="An approval, by an authority.",
        )
        self.assert_budget(lambda: self.client.get(reverse("lexicon:review", args=["english"])), 10)
