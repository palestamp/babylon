"""Reviewing an English word by one chosen meaning, which outlives the imports."""

from datetime import timedelta

from django.http import HttpResponseBase
from django.urls import reverse
from django.utils import timezone

from lexicon.dictionaries import ENGLISH
from lexicon.models import Entry, Gloss, Language, Review, SavedWord
from lexicon.services import review, senses

from .english_sources import DATABASE
from .test_review import ENGLISH_REVIEW, ReviewCase

FIRST, SECOND, THIRD = "To move fast.", "To flow.", "To manage."
HTMX = {"HX-Request": "true"}


class SenseCase(ReviewCase):
    def setUp(self) -> None:
        super().setUp()
        self.entry = Entry.objects.using(DATABASE).create(lemma="run", key="run", pos="verb")
        self.write((FIRST, ""), (SECOND, "of a river"), (THIRD, "business"))

    def write(self, *meanings: tuple[str, str]) -> None:
        """The entry as an import leaves it: every meaning a new row."""
        glosses = Gloss.objects.using(DATABASE)
        glosses.filter(entry=self.entry).delete()
        for n, (text, labels) in enumerate(meanings):
            glosses.create(
                entry=self.entry, lang=Language.ENGLISH, text=text, labels=labels, position=n, source="wiktionary"
            )
        glosses.create(entry=self.entry, lang=Language.RUSSIAN, text="бежать", position=0, source="wiktionary")

    def url(self, action: str) -> str:
        return reverse(f"lexicon:{action}", args=["english", "run", "verb"])

    def choose(self, text: str, labels: str = "") -> HttpResponseBase:
        gloss = Gloss.objects.using(DATABASE).get(entry=self.entry, text=text, labels=labels)
        return self.client.post(self.url("sense"), {"sense": gloss.digest}, headers=HTMX)

    def run_word(self) -> SavedWord:
        return SavedWord.objects.get(user=self.user, dictionary="english", lemma="run")

    def card(self) -> review.Card:
        SavedWord.objects.update(due_on=timezone.localdate())
        card = review.turn(ENGLISH, self.user).card
        assert card is not None
        return card

    def sense(self) -> senses.Sense:
        sense = self.card().sense
        assert sense is not None
        return sense


class ChoosingTests(SenseCase):
    def test_it_saves_the_word_too(self) -> None:
        response = self.choose(SECOND, "of a river")
        word = self.run_word()
        self.assertEqual((word.sense_text, word.sense_labels, word.sense_source), (SECOND, "of a river", "wiktionary"))
        self.assertEqual(word.due_on, timezone.localdate() + timedelta(days=1))
        self.assertContains(response, 'id="lexicon-note"')
        self.assertContains(response, 'aria-pressed="true"', count=1)

    def test_a_saved_word_keeps_its_note_schedule_and_answers(self) -> None:
        word = self.keep("run", "verb", "english", note="mine")
        word = self.answer(word, knew=True, dictionary=ENGLISH)
        response = self.choose(SECOND, "of a river")
        self.assertNotContains(response, 'id="lexicon-note"')  # a draft in it stays
        after = self.run_word()
        self.assertEqual(
            (after.note, after.due_on, after.stability, after.reviewed_at),
            (word.note, word.due_on, word.stability, word.reviewed_at),
        )
        self.assertEqual(Review.objects.count(), 1)

    def test_another_choice_unmarks_the_first_and_none_undoes_it(self) -> None:
        self.choose(SECOND, "of a river")
        response = self.choose(THIRD, "business")
        self.assertContains(response, 'aria-pressed="true"', count=1)
        self.assertContains(response, 'aria-pressed="false"', count=1)
        response = self.client.post(self.url("sense"), {"sense": ""}, headers=HTMX)
        self.assertContains(response, 'aria-pressed="false"', count=1)
        self.assertEqual(self.run_word().sense_text, "")
        self.assertIsNone(self.card().sense)

    def test_undoing_saves_nothing(self) -> None:
        self.client.post(self.url("sense"), {"sense": ""}, headers=HTMX)
        self.assertFalse(SavedWord.objects.exists())

    def test_forgetting_the_word_unmarks_its_meaning(self) -> None:
        self.choose(SECOND, "of a river")
        word = self.run_word()
        self.assertEqual(word.forget_warning, "Forget this word and its chosen meaning?")
        response = self.client.post(self.url("forget"), {"saved": word.pk, "version": word.version}, headers=HTMX)
        self.assertContains(response, 'aria-pressed="false"', count=1)
        self.assertFalse(SavedWord.objects.exists())

    def test_a_meaning_the_word_does_not_have(self) -> None:
        response = self.client.post(self.url("sense"), {"sense": "nonsense"}, headers=HTMX)
        self.assertContains(response, "The dictionary has changed", status_code=409)
        self.assertFalse(SavedWord.objects.exists())

    def test_without_scripts_it_leads_back_to_the_page(self) -> None:
        gloss = Gloss.objects.using(DATABASE).get(entry=self.entry, text=SECOND)
        response = self.client.post(self.url("sense"), {"sense": gloss.digest}, follow=True)
        self.assertContains(response, 'aria-pressed="true"', count=1)
        self.assertContains(response, "one meaning chosen")

    def test_only_english_words_of_several_meanings_offer_it(self) -> None:
        self.assertContains(self.client.get(self.url("word")), "review this meaning", count=3)
        self.write((FIRST, ""))
        self.assertNotContains(self.client.get(self.url("word")), "review this meaning")
        dutch = self.client.post(reverse("lexicon:sense", args=["dutch", "huis", "noun"]), {"sense": ""})
        self.assertEqual(dutch.status_code, 404)

    def test_the_saved_page_shows_it(self) -> None:
        self.choose(THIRD, "business")
        page = reverse("lexicon:saved", args=["english"])
        self.assertContains(self.client.get(page), THIRD)
        self.assertNotContains(self.client.get(page), FIRST)
        self.write((FIRST, ""))
        self.assertContains(self.client.get(page), "this meaning changed: choose again")


class CardTests(SenseCase):
    def test_the_chosen_meaning_answers_and_the_rest_is_folded(self) -> None:
        self.choose(THIRD, "business")
        card = self.card()
        self.assertEqual((self.sense().text, card.others), (THIRD, ["To move fast", "To flow"]))
        response = self.client.get(ENGLISH_REVIEW)
        self.assertContains(response, 'one chosen meaning: <span class="lexicon-labels">business</span>')
        self.assertContains(response, "Russian, for the word as a whole:")
        content = response.content.decode()
        self.assertLess(content.index(THIRD), content.index("other meanings and Russian"))
        self.assertLess(content.index("other meanings and Russian"), content.index("To move fast"))

    def test_a_word_without_a_choice_is_as_before(self) -> None:
        self.keep("run", "verb", "english")
        response = self.client.get(ENGLISH_REVIEW)
        self.assertContains(response, "To move fast; To flow; To manage")
        self.assertNotContains(response, "chosen meaning")
        self.assertNotContains(response, "other meanings")


class ImportTests(SenseCase):
    def test_the_meaning_is_found_wherever_it_moved(self) -> None:
        self.choose(SECOND, "of a river")
        self.write((THIRD, "business"), (FIRST, ""), ("to  FLOW.", "of a river"))
        sense = self.sense()
        self.assertEqual(sense.text, "to  FLOW.")
        self.assertIsNotNone(sense.gloss)

    def test_of_two_that_say_the_same_the_labels_decide(self) -> None:
        self.write((SECOND, "of a river"), (SECOND, "of time"))
        self.choose(SECOND, "of time")
        self.write((SECOND, "of time"), (SECOND, "of a river"))
        self.assertEqual(self.sense().labels, "of time")
        self.write((SECOND, "of a river"), (SECOND, "of time"))
        self.assertEqual(self.sense().labels, "of time")
        self.write((FIRST, ""), (SECOND, "figurative"))
        self.assertEqual(self.sense().labels, "figurative")

    def test_a_meaning_that_is_gone_is_still_asked_and_said_to_have_changed(self) -> None:
        self.choose(SECOND, "of a river")
        self.write((FIRST, ""), (THIRD, "business"))
        self.assertEqual((self.sense().text, self.sense().gloss), (SECOND, None))
        self.assertContains(self.client.get(ENGLISH_REVIEW), "no longer words this meaning so")
        self.assertContains(self.client.get(self.url("word")), "no longer worded so")
        self.choose(THIRD, "business")
        self.assertNotContains(self.client.get(self.url("word")), "no longer worded so")
