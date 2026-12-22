"""Query-count budgets of the dictionary pages: constant however much data there is, counted on both databases (the
words' and the main one). When a budget fails after a legitimate change, raise the ceiling and say why."""

from collections.abc import Callable

from django.contrib.auth.models import Permission, User
from django.db import connections
from django.http.response import HttpResponseBase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from dutch.models import Entry, Form, Gloss, Language, Lookup, SavedWord, Term
from dutch.routers import DATABASE
from webapp.harness import QueryBudgetCase

from .sources import DutchCase


class DutchBudgets(DutchCase, QueryBudgetCase):
    def setUp(self) -> None:
        self.client.defaults["HTTP_HOST"] = "127.0.0.1"
        self.user = User.objects.create_user("reader", password="pw")
        self.user.user_permissions.add(Permission.objects.get(codename="open_dutch"))
        self.client.force_login(self.user)
        self.rounds = 0
        # measured from the second time on: a first lookup inserts, a repeated one updates; no saved list empty
        SavedWord.objects.create(user=self.user, lemma="huis", pos="noun")
        Lookup.objects.create(user=self.user, lemma="lopen", pos="verb", looked_up_at="2026-12-21T09:00Z")

    def grow(self, count: int) -> object:
        """Each round: a noun found by `huis` as a form, by `house` and by `дом`, with meanings; a saved word; a lookup."""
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
            SavedWord.objects.create(user=self.user, lemma=entry.lemma, pos="noun")
            Lookup.objects.create(user=self.user, lemma=entry.lemma, pos="noun", looked_up_at="2026-12-21T10:00Z")
        return None

    def count(self, call: Callable[[], HttpResponseBase]) -> int:
        with (
            CaptureQueriesContext(connections["default"]) as main,
            CaptureQueriesContext(connections[DATABASE]) as words,
        ):
            response = call()
        self.assertEqual(response.status_code, 200)
        return len(main) + len(words)

    def test_home(self) -> None:
        # session, user, lookups, messages' session; is the dictionary empty
        self.assert_budget(lambda: self.client.get(reverse("dutch:home")), 6)

    def test_a_dutch_search(self) -> None:
        # session, user; exact, forms, English terms, entries, glosses; recent; empty
        self.assert_budget(lambda: self.client.get(reverse("dutch:home"), {"q": "huis"}), 11)

    def test_a_russian_search(self) -> None:
        self.assert_budget(lambda: self.client.get(reverse("dutch:home"), {"q": "дом"}), 9)

    def test_a_word(self) -> None:
        # session, user; the entry and its glosses, examples, forms; Google's translations; other parts; saved?
        self.assert_budget(lambda: self.client.get(reverse("dutch:word", args=["lopen", "verb"])), 11)

    def test_a_word_opened_from_a_search(self) -> None:
        # as a word, and the lookup saved and trimmed
        url = reverse("dutch:word", args=["lopen", "verb"])
        self.assert_budget(lambda: self.client.get(url, {"from": "search"}), 18)

    def test_saved_words(self) -> None:
        # session, user, messages, saved words; their entry ids, entries and glosses
        self.assert_budget(lambda: self.client.get(reverse("dutch:saved")), 8)
