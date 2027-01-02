"""Save and Forget say what they mean, so a repeated or stale request never takes away a note or a history."""

from typing import Any

from django.contrib.auth.models import User
from django.urls import reverse

from lexicon.models import Entry, Language, MachineTranslation, Review, SavedWord, Term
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


class HeartTests(DutchCase):
    """A result is saved and forgotten from the list, by the heart beside it."""

    def setUp(self) -> None:
        self.client.defaults["HTTP_HOST"] = "127.0.0.1"
        self.user = User.objects.create_superuser("reader", password="p")
        self.client.force_login(self.user)
        self.pk = Entry.objects.using(DATABASE).get(lemma="huis", pos="noun").pk

    def find(self, query: str) -> Any:
        return self.client.get(reverse("lexicon:home", args=["dutch"]), {"q": query})

    def press(self, route: str, data: dict[str, Any], lemma: str = "huis", pos: str = "noun", **kwargs: Any) -> Any:
        return self.client.post(reverse(f"lexicon:{route}", args=["dutch", lemma, pos]), data, **kwargs)

    def test_a_result_shows_whether_it_is_saved(self) -> None:
        save_word(DUTCH, User.objects.create_superuser("other", password="p"), "huis", "noun")
        SavedWord.objects.create(user=self.user, dictionary="dutch", lemma="huis", pos="verb")  # spelt alike
        self.assertContains(self.find("huis"), 'aria-pressed="false" aria-label="save huis (noun)"')

        save_word(DUTCH, self.user, "huis", "noun")
        self.assertContains(self.find("huis"), 'aria-pressed="true" aria-label="save huis (noun)"')

    def test_every_list_has_hearts(self) -> None:
        for query, section in (("huis", "w"), ("house", "e"), ("дом", "r"), ("hui", "n")):
            with self.subTest(query=query):
                self.assertContains(self.find(query), f'id="lexicon-heart-{section}-{self.pk}"', count=1)

    def test_a_word_listed_twice_names_both_its_rows(self) -> None:
        Term.objects.using(DATABASE).create(entry_id=self.pk, lang=Language.ENGLISH, key="huis", weight=1)
        rows = f"w-{self.pk} e-{self.pk}"
        self.assertContains(self.find("huis"), f'name="rows" value="{rows}"', count=2)

        response = self.press("save", {"intent": "save", "rows": rows}, headers=HTMX)

        for row in rows.split():
            self.assertContains(response, f'id="lexicon-heart-{row}" class="lexicon-heart" hx-swap-oob="true"')
        self.assertContains(response, 'aria-pressed="true"', count=2)
        self.assertNotContains(response, 'id="lexicon-save"')  # that is the word page's

    def test_forgetting_empties_the_heart_and_asks_only_where_something_is_lost(self) -> None:
        word = save_word(DUTCH, self.user, "huis", "noun")
        self.assertNotContains(self.find("huis"), "hx-confirm")
        word.note = "mine"
        word.save()
        self.assertContains(self.find("huis"), 'hx-confirm="Forget this word and its note?"')

        data = {"saved": word.pk, "version": word.version, "rows": f"w-{self.pk}"}
        response = self.press("forget", data, headers=HTMX)

        self.assertContains(response, 'aria-pressed="false"')
        self.assertFalse(SavedWord.objects.exists())

    def test_a_stale_heart_forgets_nothing_and_says_why(self) -> None:
        word = save_word(DUTCH, self.user, "huis", "noun")
        stale = {"saved": word.pk, "version": word.version, "rows": f"w-{self.pk}"}
        SavedWord.objects.update(note="written since")

        response = self.press("forget", stale, headers=HTMX)

        self.assertContains(response, "it is still saved")
        self.assertContains(response, 'aria-pressed="true"')
        self.assertContains(response, "Forget this word and its note?")
        self.assertEqual(SavedWord.objects.count(), 1)

    def test_a_word_without_an_answer_says_it_needs_a_note(self) -> None:
        said = "needs a note to be reviewed"
        entry = Entry.objects.using(DATABASE).create(lemma="huisvesten", key="huisvesten", pos="verb")
        self.assertNotContains(self.find("huisvesten"), said)

        data = {"intent": "save", "rows": f"w-{entry.pk}"}
        self.assertContains(self.press("save", data, "huisvesten", "verb", headers=HTMX), said)
        self.assertContains(self.find("huisvesten"), said)

        google = MachineTranslation.objects.create(
            dictionary="dutch", lemma="huisvesten", pos="verb", lang="en", text="to house"
        )
        self.assertNotContains(self.find("huisvesten"), said)
        google.delete()
        SavedWord.objects.update(note="mine")
        self.assertNotContains(self.find("huisvesten"), said)

    def test_a_word_paused_by_the_person_needs_no_note(self) -> None:
        save_word(DUTCH, self.user, "huis", "noun")
        SavedWord.objects.update(paused=True)
        self.assertNotContains(self.find("huis"), "needs a note")

    def test_only_what_names_a_row_is_answered(self) -> None:
        response = self.press("save", {"intent": "save", "rows": 'w-1 "><script> main'}, headers=HTMX)
        self.assertContains(response, '<form id="lexicon-heart-', count=1)
        self.assertNotContains(response, "<script>")

    def test_without_scripts_it_leads_back_to_the_search(self) -> None:
        back = f"{reverse('lexicon:home', args=['dutch'])}?q=het%20huis"
        self.assertContains(self.find("het huis"), f'name="next" value="{back}"')
        response = self.press("save", {"intent": "save", "rows": f"w-{self.pk}", "next": back})
        self.assertRedirects(response, back)
