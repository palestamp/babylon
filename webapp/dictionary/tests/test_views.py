"""The pages: search (whole and as HTMX results), a word, saving, Google Translate, and what each person keeps."""

from unittest import mock

import requests
from django.contrib.auth.models import Permission, User
from django.test import override_settings
from django.urls import reverse

from dictionary.models import Entry, Lookup, MachineTranslation, SavedWord
from dictionary.routers import DATABASE
from dictionary.services import words

from .sources import DictionaryCase


def reader(name: str = "reader") -> User:
    user = User.objects.create_user(name, password="pw")
    user.user_permissions.add(Permission.objects.get(codename="open_dictionary"))
    return user


def word_url(lemma: str, pos: str, action: str = "word") -> str:
    return reverse(f"dictionary:{action}", args=[lemma, pos])


class PageTests(DictionaryCase):
    def setUp(self) -> None:
        self.client.defaults["HTTP_HOST"] = "127.0.0.1"
        self.user = reader()
        self.client.force_login(self.user)

    def test_search_shows_every_direction_and_remembers_it(self) -> None:
        response = self.client.get(reverse("dictionary:home"), {"q": "house"})
        self.assertContains(response, "Dutch for English “house”")
        self.assertContains(response, word_url("huis", "noun"))
        self.assertContains(response, 'dictionary-article-het">het</span>', html=False)
        self.assertEqual(list(Lookup.objects.filter(user=self.user).values_list("query", flat=True)), ["house"])

    def test_htmx_gets_only_the_results(self) -> None:
        response = self.client.get(
            reverse("dictionary:home"), {"q": "дом"}, headers={"HX-Request": "true", "HX-Target": "dictionary-results"}
        )
        self.assertContains(response, "Dutch for Russian “дом”")
        self.assertNotContains(response, "<html")

    def test_a_search_finding_nothing_is_not_remembered(self) -> None:
        response = self.client.get(reverse("dictionary:home"), {"q": "xyzzy"})
        self.assertContains(response, "Nothing found for “xyzzy”")
        self.assertFalse(Lookup.objects.exists())

    def test_recent_lookups_are_listed(self) -> None:
        words.record_lookup(self.user, "huis")
        words.record_lookup(self.user, "lopen")
        words.record_lookup(self.user, "huis")
        self.assertEqual([lookup.query for lookup in words.recent(self.user)], ["huis", "lopen"])
        self.assertContains(self.client.get(reverse("dictionary:home")), "?q=lopen")

    def test_only_the_latest_lookups_are_kept(self) -> None:
        with mock.patch.object(words, "LOOKUPS_KEPT", 2):
            for query in ("a", "b", "c"):
                words.record_lookup(self.user, query)
        self.assertEqual(set(Lookup.objects.values_list("query", flat=True)), {"b", "c"})

    def test_an_empty_dictionary_says_how_to_build_it(self) -> None:
        Entry.objects.using(DATABASE).all().delete()
        self.assertContains(self.client.get(reverse("dictionary:home")), "import_dictionary")

    def test_a_noun(self) -> None:
        response = self.client.get(word_url("huis", "noun"))
        self.assertContains(response, "plural <strong>de huizen</strong>", html=False)
        self.assertContains(response, "дом, здание")
        self.assertContains(response, "I live in a small house.")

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
        self.assertEqual(self.client.post(word_url("nergens", "noun", "save")).status_code, 404)

    def test_saving_and_forgetting(self) -> None:
        response = self.client.post(word_url("huis", "noun", "save"), headers={"HX-Request": "true"})
        self.assertContains(response, "saved ✓")
        self.assertTrue(SavedWord.objects.filter(user=self.user, lemma="huis", pos="noun").exists())
        self.assertContains(self.client.get(reverse("dictionary:saved")), "a house, home; residence")
        response = self.client.post(word_url("huis", "noun", "save"), {"next": reverse("dictionary:saved")})
        self.assertRedirects(response, reverse("dictionary:saved"))
        self.assertFalse(SavedWord.objects.exists())

    def test_saving_never_redirects_elsewhere(self) -> None:
        response = self.client.post(word_url("huis", "noun", "save"), {"next": "https://evil.example/"})
        self.assertRedirects(response, word_url("huis", "noun"))

    def test_a_saved_word_an_import_dropped_stays_listed(self) -> None:
        SavedWord.objects.create(user=self.user, lemma="verdwenen", pos="noun")
        self.assertContains(self.client.get(reverse("dictionary:saved")), "no longer in the dictionary")

    def test_each_person_sees_only_their_own(self) -> None:
        other = reader("other")
        SavedWord.objects.create(user=other, lemma="huis", pos="noun")
        words.record_lookup(other, "geheim")
        self.assertContains(self.client.get(reverse("dictionary:saved")), "Nothing saved yet")
        self.assertNotContains(self.client.get(reverse("dictionary:home")), "geheim")
        self.assertContains(self.client.get(word_url("huis", "noun")), ">save<", html=False)


@override_settings(GOOGLE_TRANSLATE_API_KEY="key")
class GoogleTests(DictionaryCase):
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

    def test_it_needs_the_permission(self) -> None:
        self.client.force_login(reader("plain"))
        self.assertEqual(self.client.post(word_url("tuinhuis", "noun", "translate"), {"lang": "ru"}).status_code, 403)
        self.assertNotContains(self.client.get(word_url("tuinhuis", "noun")), "with Google")
