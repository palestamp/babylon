"""Save and Forget say what they mean, so a repeated or stale request never takes away a note or a history."""

from typing import Any

from django.contrib.auth.models import User
from django.urls import reverse

from lexicon.models import Entry, Review, SavedWord
from lexicon.services import review
from lexicon.services.words import save_word

from ..dictionaries import DUTCH
from .sources import DATABASE, DutchCase

HTMX = {"HX-Request": "true"}


class SaveAndForgetTests(DutchCase):
    def setUp(self) -> None:
        self.user = User.objects.create_superuser("reader", password="p")
        self.client.force_login(self.user)

    def post(self, route: str, data: dict[str, Any], **kwargs: Any) -> Any:
        return self.client.post(reverse(f"lexicon:{route}", args=["dutch", "huis", "noun"]), data, **kwargs)

    def kept(self, note: str = "mine") -> SavedWord:
        word = save_word(DUTCH, self.user, "huis", "noun")
        word.note = note
        word.save()
        return word

    def forgetting(self, word: SavedWord) -> dict[str, Any]:
        return {"saved": word.pk, "version": word.version}

    def test_saving_again_keeps_everything(self) -> None:
        word = self.kept()
        word.due_on = word.created_at.date()
        word.save()
        review.answer(DUTCH, self.user, word.pk, knew=True, seen=review.stamp(word))
        before = SavedWord.objects.values().get()

        for _ in range(2):
            self.assertContains(self.post("save", {"intent": "save"}, headers=HTMX), "saved ✓")

        self.assertEqual(SavedWord.objects.values().get(), before)
        self.assertEqual(Review.objects.count(), 1)

    def test_a_request_without_intent_changes_nothing(self) -> None:
        self.kept()

        self.assertEqual(self.post("save", {}).status_code, 409)
        self.assertEqual(SavedWord.objects.count(), 1)

    def test_forgetting_twice_keeps_a_word_saved_again_in_between(self) -> None:
        stale = self.forgetting(self.kept())
        self.post("forget", stale)
        again = self.kept("new")

        self.post("forget", stale)

        self.assertEqual(SavedWord.objects.get().pk, again.pk)

    def test_forgetting_what_changed_since_is_refused(self) -> None:
        stale = self.forgetting(self.kept())
        SavedWord.objects.update(note="written since")

        response = self.post("forget", stale, headers=HTMX)

        self.assertContains(response, "it is still saved")
        self.assertContains(response, "Forget this word and its note?")
        self.assertEqual(SavedWord.objects.count(), 1)

    def test_someone_else_cannot_forget_it(self) -> None:
        data = self.forgetting(self.kept())
        self.client.force_login(User.objects.create_superuser("other", password="p"))

        self.post("forget", data)

        self.assertEqual(SavedWord.objects.count(), 1)

    def test_a_stale_note_keeps_both_and_can_then_replace(self) -> None:
        stale = {"note": "my draft", "seen": self.kept("").note_version}
        SavedWord.objects.update(note="theirs")

        for headers in (HTMX, {}):
            with self.subTest(headers=headers):
                response = self.post("note", stale, headers=headers)

                self.assertContains(response, "changed elsewhere")
                self.assertContains(response, "theirs")
                self.assertContains(response, "my draft")
                self.assertNotContains(response, "note kept</span>")
                self.assertEqual(SavedWord.objects.get().note, "theirs")

        self.post("note", {"note": "my draft", "seen": SavedWord.objects.get().note_version})
        self.assertEqual(SavedWord.objects.get().note, "my draft")

    def test_a_note_for_a_word_forgotten_meanwhile_keeps_the_draft(self) -> None:
        stale = {"note": "my draft", "seen": self.kept().note_version}
        SavedWord.objects.all().delete()

        response = self.post("note", stale, headers=HTMX)

        self.assertContains(response, "forgotten since")
        self.assertContains(response, "my draft")
        self.assertFalse(SavedWord.objects.exists())

    def test_a_word_the_dictionary_dropped_is_still_saved(self) -> None:
        self.kept()
        Entry.objects.using(DATABASE).filter(lemma="huis").delete()

        self.assertEqual(save_word(DUTCH, self.user, "huis", "noun").note, "mine")
