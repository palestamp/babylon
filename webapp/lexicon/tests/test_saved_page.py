"""Looking through a volume of saved words: its search, filters and pages, and the way to a word and back."""

from datetime import timedelta
from html import unescape
from typing import Any

from django.contrib.auth.models import User
from django.test import SimpleTestCase
from django.urls import reverse
from django.utils import timezone

from lexicon.dictionaries import DUTCH
from lexicon.models import Entry, SavedWord
from lexicon.services import review
from lexicon.services.search import BATCH, entry_ids

from .sources import DATABASE, DutchCase
from .test_views import reader

SAVED = "/lexicon/dutch/saved/"


class SavedPageCase(DutchCase):
    def setUp(self) -> None:
        self.client.defaults["HTTP_HOST"] = "127.0.0.1"
        self.user = reader()
        self.client.force_login(self.user)

    def keep(self, lemma: str = "huis", pos: str = "noun", note: str = "", *, days: int = 1, **more: Any) -> SavedWord:
        """A saved word due in `days` days."""
        due_on = timezone.localdate() + timedelta(days=days)
        fields: dict[str, Any] = {"user": self.user, "dictionary": "dutch", "due_on": due_on, **more}
        return SavedWord.objects.create(lemma=lemma, pos=pos, note=note, **fields)

    def keep_many(self, count: int, note: str = "", *, days: int = 1, held: bool = True) -> None:
        """`woord1` … `woord<count>`, the last one the latest."""
        names = [f"woord{n}" for n in range(1, count + 1)]
        if held:
            Entry.objects.using(DATABASE).bulk_create(Entry(lemma=name, key=name, pos="noun") for name in names)
        due_on = timezone.localdate() + timedelta(days=days)
        SavedWord.objects.bulk_create(
            SavedWord(user=self.user, dictionary="dutch", lemma=name, pos="noun", note=note, due_on=due_on)
            for name in names
        )

    def shown(self, **params: str | int) -> list[str]:
        return [item.word.lemma for item in self.client.get(SAVED, dict(params)).context["saved"]]


class FindingTests(SavedPageCase):
    def test_by_a_note_or_a_lemma_whatever_the_case(self) -> None:
        self.keep(note="Aan de Gracht\nв Доме книги")
        self.keep("lopen", "verb")
        for text in ("gracht", "HUI", "доме", "ДОМЕ КНИГИ", " huis "):
            with self.subTest(text=text):
                self.assertEqual(self.shown(q=text), ["huis"])
        self.assertEqual(self.shown(q=""), ["lopen", "huis"])

    def test_the_count_found_stands_beside_the_total(self) -> None:
        self.keep(note="gracht")
        self.keep("lopen", "verb")
        response = self.client.get(SAVED, {"q": "gracht"})
        self.assertContains(response, "1 of 2")
        self.assertContains(response, 'Dutch <span class="lexicon-muted">2</span>')
        self.assertNotContains(self.client.get(SAVED), "of 2")

    def test_nothing_found_is_not_nothing_saved(self) -> None:
        self.keep()
        response = self.client.get(SAVED, {"q": "xyzzy"})
        self.assertContains(response, "No saved word matches")
        self.assertNotContains(response, "Nothing saved yet")

    def test_another_persons_notes_are_not_searched(self) -> None:
        self.keep(note="gracht", user=User.objects.create_user("other"))
        self.assertEqual(self.shown(q="gracht"), [])

    def test_with_notes(self) -> None:
        self.keep(note="gracht")
        self.keep("lopen", "verb")
        self.keep("groot", "adj", note="straat")
        self.assertEqual(self.shown(show="notes"), ["groot", "huis"])
        self.assertEqual(self.shown(show="notes", q="gracht"), ["huis"])
        self.assertEqual(len(self.shown(show="xyzzy")), 3)

    def test_due_today_is_what_the_review_has(self) -> None:
        self.keep(days=-3)
        self.keep("lopen", "verb", days=0)
        self.keep("groot", "adj", days=1)
        self.keep("dropped", days=0)
        self.assertEqual(self.shown(show="due"), ["lopen", "huis"])  # the latest saved first
        self.assertEqual(review.turn(DUTCH, self.user).left, 2)

    def test_only_the_part_of_speech_saved_is_shown(self) -> None:
        Entry.objects.using(DATABASE).create(lemma="huis", key="huis", pos="verb")
        self.keep()
        item = self.client.get(SAVED).context["saved"][0]
        self.assertEqual(item.found.entry.pos, "noun")


class PagesTests(SavedPageCase):
    def test_thirty_a_page_latest_first(self) -> None:
        self.keep_many(65)
        self.assertEqual(self.shown()[::29], ["woord65", "woord36"])
        self.assertEqual(self.shown(page=3), [f"woord{n}" for n in range(5, 0, -1)])
        self.assertEqual(self.shown(page=9), self.shown(page=3))
        self.assertEqual(self.shown(page="x"), self.shown())
        first, last = self.client.get(SAVED), self.client.get(SAVED, {"page": 3})
        self.assertContains(first, "page 1 of 3")
        self.assertNotContains(first, "← newer")
        self.assertNotContains(last, "older →")

    def test_a_page_keeps_the_search(self) -> None:
        self.keep_many(35, note="a & b")
        response = self.client.get(SAVED, {"q": "a & b", "show": "notes"})
        self.assertEqual(response.context["later"], f"{SAVED}?q=a+%26+b&show=notes&page=2")
        self.assertEqual(self.client.get(response.context["later"]).context["page"].number, 2)

    def test_a_word_leads_back_to_its_place(self) -> None:
        self.keep(note="a & b")
        self.keep_many(35, note="a & b")
        response = self.client.get(SAVED, {"q": "a & b", "page": "2"})
        word = reverse("lexicon:word", args=["dutch", "huis", "noun"])
        link = f"{word}?from=saved&q=a+%26+b&page=2"
        self.assertIn(f'href="{link}"', unescape(response.content.decode()))
        self.assertContains(self.client.get(link), 'href="/lexicon/dutch/saved/?q=a+%26+b&amp;page=2">← saved words')
        self.assertNotContains(self.client.get(word), "← saved words")

    def test_only_a_dropped_word_is_forgotten_from_the_list(self) -> None:
        self.keep()
        self.assertNotContains(self.client.get(SAVED), ">forget<")
        gone = self.keep("dropped", note="gracht")
        response = self.client.get(SAVED, {"q": "gracht"})
        self.assertContains(response, "Forget this word and its note?")
        self.assertContains(response, f'name="next" value="{SAVED}?q=gracht"')
        url = reverse("lexicon:forget", args=["dutch", "dropped", "noun"])
        data = {"saved": gone.pk, "version": gone.version, "next": f"{SAVED}?q=gracht"}
        self.assertRedirects(self.client.post(url, data), f"{SAVED}?q=gracht")
        self.assertEqual(SavedWord.objects.get().lemma, "huis")


class NextDayTests(SavedPageCase):
    def test_words_the_import_dropped_are_passed_over_however_many(self) -> None:
        self.keep_many(review.AHEAD + 5, days=2, held=False)
        self.assertIsNone(review.next_due(DUTCH, self.user))
        self.keep(days=9)
        self.assertEqual(review.next_due(DUTCH, self.user), timezone.localdate() + timedelta(days=9))
        self.assertContains(self.client.get(SAVED), "Nothing to review today, next word on")

    def test_more_words_due_than_are_looked_up_at_once(self) -> None:
        self.keep_many(BATCH + 5, days=0)
        self.keep("dropped", days=-5)
        self.keep(days=-1)
        self.assertEqual(len(review.due(DUTCH, self.user)), BATCH + 6)
        turn = review.turn(DUTCH, self.user)
        assert turn.card is not None
        self.assertEqual((turn.card.word.lemma, turn.left), ("huis", BATCH + 6))


class EntryIdsTests(SimpleTestCase):
    def test_no_words_need_no_query(self) -> None:
        self.assertEqual(entry_ids(DATABASE, []), {})
