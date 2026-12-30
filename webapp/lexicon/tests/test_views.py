"""The pages: search (whole and as HTMX results), a word, saving with a note, the volumes, Google Translate."""

from typing import Any
from unittest import mock

import requests
from django.contrib.auth.models import Permission, User
from django.test import override_settings
from django.urls import reverse
from django.utils.html import strip_tags

from lexicon.dictionaries import DUTCH
from lexicon.models import Entry, Gloss, Lookup, MachineTranslation, SavedWord
from lexicon.services import words

from .sources import DATABASE, DutchCase


def reader(name: str = "reader") -> User:
    user = User.objects.create_user(name, password="pw")
    user.user_permissions.add(Permission.objects.get(codename="open_lexicon"))
    return user


SAVE = {"intent": "save"}


def word_url(lemma: str, pos: str, action: str = "word") -> str:
    return reverse(f"lexicon:{action}", args=["dutch", lemma, pos])


HOME = "/lexicon/dutch/"
SAVED = "/lexicon/dutch/saved/"


class PageTests(DutchCase):
    def setUp(self) -> None:
        self.client.defaults["HTTP_HOST"] = "127.0.0.1"
        self.user = reader()
        self.client.force_login(self.user)

    def test_search_shows_every_direction(self) -> None:
        response = self.client.get(HOME, {"q": "house"})
        self.assertContains(response, "Dutch for English “house”")
        self.assertContains(response, f'href="{word_url("huis", "noun")}?from=search"')
        self.assertContains(response, 'lexicon-article-het">het</span>', html=False)

    def test_htmx_gets_only_the_results(self) -> None:
        response = self.client.get(HOME, {"q": "дом"}, headers={"HX-Request": "true", "HX-Target": "lexicon-results"})
        self.assertContains(response, "Dutch for Russian “дом”")
        self.assertNotContains(response, "<html")

    def test_a_search_finding_nothing_says_so(self) -> None:
        response = self.client.get(HOME, {"q": "xyzzy"})
        self.assertContains(response, "Nothing found for “xyzzy”")

    def test_a_search_alone_remembers_nothing(self) -> None:
        htmx = {"HX-Request": "true", "HX-Target": "lexicon-results"}
        for query in ("huis", "house", "дом"):
            self.client.get(HOME, {"q": query})
            self.client.get(HOME, {"q": query}, headers=htmx)
        self.assertFalse(Lookup.objects.exists())

    def test_a_word_opened_from_the_results_is_listed(self) -> None:
        for lemma, pos in (("huis", "noun"), ("lopen", "verb"), ("huis", "noun")):
            self.client.get(word_url(lemma, pos), {"from": "search"})
        self.assertEqual(
            [(w.lemma, w.pos) for w in words.recent(DUTCH, self.user)], [("huis", "noun"), ("lopen", "verb")]
        )
        self.assertContains(self.client.get(HOME), f'href="{word_url("lopen", "verb")}"')

    def test_a_word_opened_from_elsewhere_is_not_listed(self) -> None:
        self.client.get(word_url("huis", "noun"))
        self.client.get(word_url("nergens", "noun"), {"from": "search"})  # no such word
        self.assertFalse(Lookup.objects.exists())

    def test_only_the_latest_lookups_are_kept(self) -> None:
        with mock.patch.object(words, "LOOKUPS_KEPT", 2):
            for lemma in ("a", "b", "c"):
                words.record_lookup(DUTCH, self.user, lemma, "noun")
        self.assertEqual(set(Lookup.objects.values_list("lemma", flat=True)), {"b", "c"})

    def forget(self, word: SavedWord, data: dict[str, str] | None = None) -> Any:
        url = word_url(word.lemma, word.pos, "forget")
        return self.client.post(url, {"saved": word.pk, "version": word.version} | (data or {}))

    def test_an_empty_dictionary_says_how_to_build_it(self) -> None:
        Entry.objects.using(DATABASE).all().delete()
        self.assertContains(self.client.get(HOME), "import_lexicon dutch")

    def test_a_noun(self) -> None:
        response = self.client.get(word_url("huis", "noun"))
        self.assertContains(response, "plural <strong>de huizen</strong>", html=False)
        self.assertContains(response, "дом, здание")
        self.assertContains(response, "I live in a small house.")

    def test_a_noun_shows_what_belongs_to_a_meaning_beside_it(self) -> None:
        text = " ".join(strip_tags(self.client.get(word_url("pad", "noun")).content.decode()).split())
        self.assertIn("path (narrow road, usually unpaved) het pad plural de paden diminutive het paadje", text)
        self.assertIn("toad (an amphibian of the order Anura) de pad plural de padden diminutive het padje", text)
        self.assertEqual(text.count("de paden"), 1)  # not for the word as a whole
        self.assertNotContains(self.client.get(word_url("huis", "noun")), "lexicon-noun-facts")

    def test_a_noun_that_takes_either_article_says_so(self) -> None:
        response = self.client.get(word_url("deksel", "noun"))
        self.assertContains(response, "both articles are used")
        self.assertNotContains(response, "lexicon-noun-facts")
        self.assertNotContains(self.client.get(word_url("pad", "noun")), "both articles are used")

    def test_one_meaning_that_takes_either_article_says_so(self) -> None:
        toad = Gloss.objects.using(DATABASE).get(entry__lemma="pad", text__startswith="toad")
        toad.article = "de/het"
        toad.save()
        text = " ".join(strip_tags(self.client.get(word_url("pad", "noun")).content.decode()).split())
        self.assertIn("order Anura) de or het pad plural", text)

    def test_a_verb_is_conjugated(self) -> None:
        response = self.client.get(word_url("opbellen", "verb"))
        self.assertContains(response, "dat ik opbel")
        self.assertContains(response, "heb opgebeld")
        self.assertContains(response, "perfect with <strong>hebben</strong>", html=False)

    def test_a_verb_no_source_conjugates_follows_the_pattern(self) -> None:
        response = self.client.get(word_url("zuchten", "verb"))
        self.assertContains(response, "zuchtte")
        self.assertContains(response, "follow the regular pattern")
        self.assertContains(response, "auxiliary (hebben or zijn) isn't known")

    def test_an_adjective(self) -> None:
        self.assertContains(
            self.client.get(word_url("groot", "adj")), "comparative <strong>groter</strong>", html=False
        )

    def test_an_unknown_word_is_a_404(self) -> None:
        self.assertEqual(self.client.get(word_url("nergens", "noun")).status_code, 404)
        self.assertEqual(self.client.post(word_url("nergens", "noun", "save"), SAVE).status_code, 404)

    def test_saving_and_forgetting(self) -> None:
        response = self.client.post(word_url("huis", "noun", "save"), SAVE, headers={"HX-Request": "true"})
        self.assertContains(response, "saved ✓")
        self.assertTrue(SavedWord.objects.filter(user=self.user, dictionary="dutch", lemma="huis", pos="noun").exists())
        self.assertContains(self.client.get(SAVED), "a house, home; residence")
        response = self.forget(SavedWord.objects.get(), {"next": SAVED})
        self.assertRedirects(response, SAVED)
        self.assertFalse(SavedWord.objects.exists())

    def test_saving_never_redirects_elsewhere(self) -> None:
        response = self.client.post(word_url("huis", "noun", "save"), SAVE | {"next": "https://evil.example/"})
        self.assertRedirects(response, word_url("huis", "noun"))

    def test_a_saved_word_an_import_dropped_stays_listed(self) -> None:
        SavedWord.objects.create(user=self.user, dictionary="dutch", lemma="verdwenen", pos="noun")
        self.assertContains(self.client.get(SAVED), "no longer in the dictionary")

    def test_a_saved_word_keeps_a_note(self) -> None:
        htmx = {"HX-Request": "true"}
        self.assertNotContains(self.client.get(word_url("huis", "noun")), "Your note")
        self.assertContains(self.client.post(word_url("huis", "noun", "save"), SAVE, headers=htmx), "Your note")
        response = self.client.post(
            word_url("huis", "noun", "note"),
            {"note": " in the title\r\nof a song ", "seen": SavedWord.objects.get().note_version},
            headers=htmx,
        )
        self.assertContains(response, "note kept")
        self.assertContains(response, "Forget this word and its note?")  # the save button asks from now on
        self.assertEqual(SavedWord.objects.get().note, "in the title\nof a song")
        self.assertContains(self.client.get(word_url("huis", "noun")), "in the title")
        self.assertContains(self.client.get(SAVED), "in the title<br>of a song")

        response = self.client.post(
            word_url("huis", "noun", "note"), {"note": "x" * 3000, "seen": SavedWord.objects.get().note_version}
        )
        self.assertRedirects(response, word_url("huis", "noun"))
        self.assertEqual(len(SavedWord.objects.get().note), words.NOTE_LENGTH)

    def test_a_note_needs_a_saved_word(self) -> None:
        self.assertEqual(self.client.post(word_url("huis", "noun", "note"), {"note": "x"}).status_code, 404)

    def test_a_word_an_import_dropped_can_be_forgotten(self) -> None:
        word = SavedWord.objects.create(user=self.user, dictionary="dutch", lemma="verdwenen", pos="noun")
        self.forget(word, {"next": SAVED})
        self.assertFalse(SavedWord.objects.exists())

    def test_a_volume_holds_one_dictionarys_words(self) -> None:
        SavedWord.objects.create(user=self.user, dictionary="dutch", lemma="huis", pos="noun")
        SavedWord.objects.create(user=self.user, dictionary="other", lemma="lopen", pos="verb")
        response = self.client.get(SAVED)
        self.assertContains(response, "a house, home; residence")
        self.assertNotContains(response, "lopen")
        self.assertEqual(
            [(v.dictionary.slug, v.count) for v in words.volumes(self.user)], [("dutch", 1), ("english", 0)]
        )

    def test_the_app_opens_the_dictionary_used_last(self) -> None:
        self.assertRedirects(self.client.get(reverse("lexicon:index")), HOME)
        self.client.get(HOME)
        self.assertRedirects(self.client.get(reverse("lexicon:index")), HOME)

    def test_an_unknown_dictionary_is_a_404(self) -> None:
        for url in ("/lexicon/klingon/", "/lexicon/klingon/saved/", "/lexicon/klingon/w/huis/noun/"):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 404)

    def test_a_lemma_with_a_slash(self) -> None:
        entry = Entry.objects.using(DATABASE).create(lemma="9/11-aanslag", key="9/11-aanslag", pos="noun", article="de")
        url = word_url("9/11-aanslag", "noun")
        self.assertContains(self.client.get(HOME, {"q": "9/11-aanslag"}), f'href="{url}?from=search"')
        self.assertContains(self.client.get(url), entry.lemma)
        self.client.post(word_url(entry.lemma, "noun", "save"), SAVE)
        seen = SavedWord.objects.get().note_version
        self.client.post(word_url(entry.lemma, "noun", "note"), {"note": "n", "seen": seen})
        self.assertEqual(SavedWord.objects.get().note, "n")
        self.assertContains(self.client.get(SAVED), url)

    def test_each_person_sees_only_their_own(self) -> None:
        other = reader("other")
        SavedWord.objects.create(user=other, dictionary="dutch", lemma="huis", pos="noun")
        words.record_lookup(DUTCH, other, "geheim", "noun")
        self.assertContains(self.client.get(SAVED), "Nothing saved yet")
        self.assertNotContains(self.client.get(HOME), "geheim")
        self.assertContains(self.client.get(word_url("huis", "noun")), ">save<", html=False)


@override_settings(GOOGLE_TRANSLATE_API_KEY="key")
class GoogleTests(DutchCase):
    def setUp(self) -> None:
        self.client.defaults["HTTP_HOST"] = "127.0.0.1"
        self.user = reader()
        self.user.user_permissions.add(Permission.objects.get(codename="add_machinetranslation"))
        self.client.force_login(self.user)

    def answer(self, text: str) -> mock.Mock:
        return mock.Mock(json=mock.Mock(return_value={"data": {"translations": [{"translatedText": text}]}}))

    def test_a_word_without_russian_offers_google(self) -> None:
        response = self.client.get(word_url("tuinhuis", "noun"))
        self.assertContains(response, "translate into Russian with Google")
        self.assertNotContains(self.client.get(word_url("huis", "noun")), "with Google")

    def test_googles_answer_is_kept_for_everyone_and_attributed(self) -> None:
        with mock.patch("webapp.http_client.post_json", return_value=self.answer("садовый домик")) as post:
            response = self.client.post(word_url("tuinhuis", "noun", "translate"), {"lang": "ru"})
        self.assertRedirects(response, word_url("tuinhuis", "noun"))
        sent = post.call_args.kwargs
        self.assertEqual(sent["json"]["q"], "het tuinhuis")
        self.assertEqual(sent["headers"], {"X-goog-api-key": "key"})
        self.assertEqual(MachineTranslation.objects.get().text, "садовый домик")
        page = self.client.get(word_url("tuinhuis", "noun"))
        self.assertContains(page, "садовый домик")
        self.assertContains(page, 'href="http://translate.google.com"', html=False)

    def test_english_loses_its_article(self) -> None:
        with mock.patch("webapp.http_client.post_json", return_value=self.answer("the garden house")):
            self.client.post(word_url("tuinhuis", "noun", "translate"), {"lang": "en"})
        self.assertEqual(MachineTranslation.objects.get(lang="en").text, "garden house")

    def test_a_failure_is_said(self) -> None:
        with mock.patch("webapp.http_client.post_json", side_effect=requests.ConnectionError("down")):
            response = self.client.post(word_url("tuinhuis", "noun", "translate"), {"lang": "ru"}, follow=True)
        self.assertContains(response, "Google Translate didn")
        self.assertFalse(MachineTranslation.objects.exists())

    def test_bad_requests(self) -> None:
        self.assertEqual(self.client.post(word_url("tuinhuis", "noun", "translate"), {"lang": "fr"}).status_code, 404)
        self.assertEqual(self.client.post(word_url("nergens", "noun", "translate"), {"lang": "ru"}).status_code, 404)
        with override_settings(GOOGLE_TRANSLATE_API_KEY=""):
            self.assertEqual(
                self.client.post(word_url("tuinhuis", "noun", "translate"), {"lang": "ru"}).status_code, 404
            )
            self.assertNotContains(self.client.get(word_url("tuinhuis", "noun")), "with Google")

    def ask(self, lemma: str, lang: str, answer: Any = None, pos: str = "noun") -> tuple[Any, mock.Mock]:
        self.user.user_permissions.add(Permission.objects.get(codename="add_machinetranslation"))
        reply = mock.Mock(json=mock.Mock(return_value=answer or {"data": {"translations": [{"translatedText": "x"}]}}))
        with mock.patch("webapp.http_client.post_json", return_value=reply) as post:
            response = self.client.post(word_url(lemma, pos, "translate"), {"lang": lang}, follow=True)
        return response, post

    def test_a_word_the_dictionary_translates_is_not_asked(self) -> None:
        response, post = self.ask("huis", "en")
        post.assert_not_called()
        self.assertContains(response, "a house, home; residence")
        self.assertFalse(MachineTranslation.objects.exists())

    def test_a_stored_translation_is_kept(self) -> None:
        MachineTranslation.objects.create(dictionary="dutch", lemma="tuinhuis", pos="noun", lang="ru", text="беседка")
        _, post = self.ask("tuinhuis", "ru")
        post.assert_not_called()
        self.assertEqual(MachineTranslation.objects.get().text, "беседка")

    def test_only_the_first_miss_is_asked(self) -> None:
        _, first = self.ask("tuinhuis", "ru")
        _, again = self.ask("tuinhuis", "ru")
        self.assertEqual((first.call_count, again.call_count), (1, 0))

    def test_an_odd_answer_is_a_failed_one(self) -> None:
        for answer in (
            {"data": None},
            ["x"],
            {"data": {"translations": [{"translatedText": None}]}},
            {"data": {"translations": [{"translatedText": " "}]}},
        ):
            with self.subTest(answer=answer):
                response, _ = self.ask("tuinhuis", "ru", answer)
                self.assertContains(response, "Google Translate didn")
                self.assertFalse(MachineTranslation.objects.exists())

    def test_an_empty_translation_stored_before_is_asked_again(self) -> None:
        MachineTranslation.objects.create(dictionary="dutch", lemma="tuinhuis", pos="noun", lang="ru", text="")
        _, post = self.ask("tuinhuis", "ru")
        post.assert_called_once()
        self.assertEqual(MachineTranslation.objects.get().text, "x")

    def test_unsure_russian_alone_counts_as_none(self) -> None:
        self.user.user_permissions.add(Permission.objects.get(codename="add_machinetranslation"))
        page = self.client.get(word_url("gezellig", "adj"))
        self.assertContains(page, "No reliable Russian translation")
        self.assertContains(page, "translate into Russian with Google")
        _, post = self.ask("gezellig", "ru", pos="adj")
        post.assert_called_once()

    def test_it_needs_the_permission(self) -> None:
        self.client.force_login(reader("plain"))
        self.assertEqual(self.client.post(word_url("tuinhuis", "noun", "translate"), {"lang": "ru"}).status_code, 403)
        self.assertNotContains(self.client.get(word_url("tuinhuis", "noun")), "with Google")


class UnsureTranslationTests(DutchCase):
    """`gezellig` has only guessed Russian; `pad` has a sure one (тропа) and one a Russian word gave (жаба)."""

    def setUp(self) -> None:
        self.client.defaults["HTTP_HOST"] = "127.0.0.1"
        self.client.force_login(reader())

    def test_a_page_folds_them_away_and_opens_the_fold_when_there_is_nothing_better(self) -> None:
        pad = self.client.get(word_url("pad", "noun")).content.decode()
        sure, unsure = pad.split('<details class="lexicon-fold">')
        self.assertIn("тропа", sure)
        self.assertNotIn("жаба", sure)
        self.assertIn("жаба", unsure)
        self.assertContains(self.client.get(word_url("gezellig", "adj")), '<details class="lexicon-fold" open>')

    def test_a_row_shows_them_labelled_only_when_there_is_nothing_better(self) -> None:
        self.assertNotContains(self.client.get(HOME, {"q": "pad"}), "жаба")
        response = self.client.get(HOME, {"q": "gezellig"})
        self.assertContains(response, 'unsure: <span lang="ru">уютный; уютно</span>', html=False)
