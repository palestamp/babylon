"""Reviewing saved words: a session for each dictionary, when a word comes back, and the page."""

import re
from datetime import UTC, datetime, timedelta
from importlib import import_module
from typing import Any
from unittest import mock

from django.apps import apps
from django.contrib.auth.models import User
from django.db import connection
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from lexicon.dictionaries import DUTCH, ENGLISH, Dictionary
from lexicon.models import Entry, Gloss, Language, MachineTranslation, Review, SavedWord
from lexicon.services import review
from lexicon.services.words import save_word

from .english_sources import DATABASE as ENGLISH_DATABASE
from .sources import DATABASE, DutchCase
from .test_views import reader

spread = import_module("lexicon.migrations.0006_review").spread

DUTCH_REVIEW = "/lexicon/dutch/review/"
ENGLISH_REVIEW = "/lexicon/english/review/"
NOTHING = "Nothing left to review today"


class ReviewCase(DutchCase):
    """A reader on Monday 14 December 2026, 10:00 in Amsterdam; `now` moves the clock."""

    databases = {"default", DATABASE, ENGLISH_DATABASE}

    def setUp(self) -> None:
        self.now = datetime(2026, 12, 14, 9, tzinfo=UTC)
        clock = mock.patch("django.utils.timezone.now", lambda: self.now)
        clock.start()
        self.addCleanup(clock.stop)
        self.client.defaults["HTTP_HOST"] = "127.0.0.1"
        self.user = reader()
        self.client.force_login(self.user)

    def keep(self, lemma: str = "huis", pos: str = "noun", dictionary: str = "dutch", note: str = "") -> SavedWord:
        """A saved word that is due today."""
        return SavedWord.objects.create(
            user=self.user,
            dictionary=dictionary,
            lemma=lemma,
            pos=pos,
            note=note,
            due_on=timezone.localdate(),
        )

    def english_word(self) -> SavedWord:
        entry = Entry.objects.using(ENGLISH_DATABASE).create(lemma="gloaming", key="gloaming", pos="noun")
        Gloss.objects.using(ENGLISH_DATABASE).create(
            entry=entry, lang=Language.ENGLISH, text="The twilight of evening.", position=0, source="t"
        )
        return self.keep("gloaming", "noun", "english")

    def answer(self, word: SavedWord, knew: bool, dictionary: Dictionary = DUTCH) -> SavedWord:
        word.refresh_from_db()
        review.answer(dictionary, self.user, word.pk, knew=knew, seen=review.stamp(word))
        word.refresh_from_db()
        return word

    def top(self) -> str:
        card = review.turn(DUTCH, self.user).card
        return card.word.lemma if card else ""


class ScheduleTests(ReviewCase):
    def test_a_word_saved_today_comes_up_tomorrow(self) -> None:
        self.client.post(reverse("lexicon:save", args=["dutch", "huis", "noun"]), {"intent": "save"})
        turn = review.turn(DUTCH, self.user)
        self.assertEqual((turn.card, turn.left), (None, 0))
        self.assertEqual(turn.next_on, timezone.localdate() + timedelta(days=1))
        self.now += timedelta(days=1)
        self.assertEqual(self.top(), "huis")

    def test_a_known_word_comes_back_after_longer_each_time(self) -> None:
        word = self.keep()
        given = []
        for _ in range(3):
            word = self.answer(word, knew=True)
            days = (word.due_on - timezone.localdate()).days
            given.append(days)
            self.now += timedelta(days=days)
        self.assertEqual(given, [2, 11, 46])
        self.assertEqual(list(Review.objects.values_list("knew", flat=True)), [True, True, True])

    def test_a_forgotten_word_returns_after_the_others_until_known(self) -> None:
        huis, lopen = self.keep(), self.keep("lopen", "verb")
        self.assertEqual(self.top(), "huis")
        self.answer(huis, knew=False)
        self.assertEqual((self.top(), review.turn(DUTCH, self.user).left), ("lopen", 2))
        self.answer(lopen, knew=True)
        self.assertEqual((self.top(), review.turn(DUTCH, self.user).left), ("huis", 1))
        self.now += timedelta(minutes=1)
        self.answer(huis, knew=False)
        self.assertEqual(self.top(), "huis")
        huis = self.answer(huis, knew=True)
        self.assertEqual(self.top(), "")
        self.assertEqual(huis.due_on, timezone.localdate() + timedelta(days=1))

    def test_the_longest_overdue_comes_first(self) -> None:
        self.keep()
        late = self.keep("lopen", "verb")
        SavedWord.objects.filter(pk=late.pk).update(due_on=timezone.localdate() - timedelta(days=3))
        self.assertEqual(self.top(), "lopen")

    def test_only_the_first_answer_of_a_day_changes_what_is_remembered(self) -> None:
        word = self.answer(self.keep(), knew=False)
        first = (word.stability, word.difficulty)
        self.now += timedelta(hours=1)
        word = self.answer(word, knew=True)
        self.assertEqual((word.stability, word.difficulty), first)
        self.assertEqual(Review.objects.count(), 2)

    def test_the_day_turns_at_midnight_in_amsterdam(self) -> None:
        self.now = datetime(2026, 12, 14, 22, 30, tzinfo=UTC)  # 23:30 there
        word = self.answer(self.keep(), knew=False)
        first = word.stability
        self.now += timedelta(hours=1)  # the next day there, the same one in UTC
        word = self.answer(word, knew=False)
        second = word.stability
        self.assertNotEqual(second, first)
        self.now += timedelta(hours=1)  # the next day in UTC, the same one there
        self.assertEqual(self.answer(word, knew=True).stability, second)

    def test_an_answer_to_a_card_already_answered_is_ignored(self) -> None:
        for knew in (False, True):
            with self.subTest(knew=knew):
                word = self.keep(*(("lopen", "verb") if knew else ("huis", "noun")))
                for _ in range(2):  # a double tap sends what the card had seen both times
                    review.answer(DUTCH, self.user, word.pk, knew=knew, seen="")
                self.assertEqual(word.reviews.count(), 1)

    def test_a_word_that_is_not_due_is_left_alone(self) -> None:
        word = self.keep()
        SavedWord.objects.filter(pk=word.pk).update(due_on=timezone.localdate() + timedelta(days=5))
        self.assertIsNone(self.answer(word, knew=True).reviewed_at)

    def test_a_word_an_import_dropped_is_not_reviewed(self) -> None:
        self.keep("verdwenen")
        self.keep()
        self.assertEqual((self.top(), review.turn(DUTCH, self.user).left), ("huis", 1))
        self.assertContains(self.client.get("/lexicon/dutch/"), "1 word to review")


class SessionTests(ReviewCase):
    """Dutch and English never share a session."""

    def test_each_dictionary_shows_and_counts_only_its_own_words(self) -> None:
        self.keep()
        self.keep("lopen", "verb")
        self.english_word()
        for url, count, shown, other in (
            (DUTCH_REVIEW, "2 words left", '<span lang="nl">huis</span>', "gloaming"),
            (ENGLISH_REVIEW, "1 word left", '<span lang="en">gloaming</span>', "huis"),
        ):
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertContains(response, count)
                self.assertContains(response, shown)
                self.assertNotContains(response, other)
        for page in ("", "saved/"):
            with self.subTest(page=page):
                self.assertContains(self.client.get(f"/lexicon/dutch/{page}"), "2 words to review")
                self.assertContains(self.client.get(f"/lexicon/english/{page}"), "1 word to review")

    def test_finishing_one_leaves_the_other_untouched(self) -> None:
        dutch, english = self.keep(), self.english_word()
        response = self.client.post(
            reverse("lexicon:answer", args=["dutch", dutch.pk]),
            {"knew": "1", "seen": ""},
            headers={"HX-Request": "true"},
        )
        self.assertContains(response, NOTHING)
        self.assertNotContains(response, "gloaming")
        english.refresh_from_db()
        self.assertEqual((english.due_on, english.reviewed_at), (timezone.localdate(), None))
        self.assertEqual(review.turn(ENGLISH, self.user).left, 1)

    def test_a_session_takes_no_answer_about_the_other_dictionarys_word(self) -> None:
        english = self.english_word()
        url = reverse("lexicon:answer", args=["dutch", english.pk])
        self.assertEqual(self.client.post(url, {"knew": "1", "seen": ""}).status_code, 404)
        self.assertFalse(Review.objects.exists())

    def test_nobody_answers_anothers_word(self) -> None:
        word = self.keep()
        self.client.force_login(reader("other"))
        url = reverse("lexicon:answer", args=["dutch", word.pk])
        self.assertEqual(self.client.post(url, {"knew": "1", "seen": ""}).status_code, 404)
        self.assertContains(self.client.get(DUTCH_REVIEW), NOTHING)
        self.assertFalse(Review.objects.exists())


class PauseTests(ReviewCase):
    def pause(self, word: SavedWord, wanted: str = "1", **kwargs: Any) -> Any:
        url = reverse("lexicon:pause", args=["dutch", word.lemma, word.pos])
        response = self.client.post(url, {"saved": word.pk, "paused": wanted}, **kwargs)
        word.refresh_from_db()
        return response

    def test_a_paused_word_leaves_the_review_and_keeps_everything(self) -> None:
        word = self.answer(self.keep(note="mine"), knew=False)
        before = (word.due_on, word.stability, word.reviewed_at, word.note)
        for _ in range(2):
            response = self.pause(word, headers={"HX-Request": "true"})
            self.assertContains(response, "review paused")
            self.assertContains(response, '<span id="lexicon-due" hx-swap-oob="true"></span>', html=True)
        self.assertEqual((word.due_on, word.stability, word.reviewed_at, word.note), before)
        self.assertEqual(Review.objects.count(), 1)
        self.assertEqual(self.top(), "")
        self.assertIsNone(review.next_due(DUTCH, self.user))
        self.assertContains(self.client.get("/lexicon/dutch/saved/"), "noun · review paused")
        self.assertNotContains(self.client.get("/lexicon/dutch/saved/?show=due"), "review paused")

    def test_an_open_card_of_a_paused_word_is_not_graded(self) -> None:
        word = self.keep()
        self.pause(word)
        word = self.answer(word, knew=True)
        self.assertIsNone(word.reviewed_at)
        self.assertFalse(Review.objects.exists())

    def test_resumed_after_a_gap_an_overdue_word_is_due_and_remembered(self) -> None:
        word = self.answer(self.keep(), knew=True)
        self.pause(word)
        stability = word.stability
        self.now += timedelta(days=40)
        self.assertEqual(self.top(), "")
        self.client.force_login(self.user)  # the session is over by then
        self.pause(word, "0")
        self.assertEqual((self.top(), word.stability), ("huis", stability))
        self.assertGreater((self.answer(word, knew=True).due_on - timezone.localdate()).days, 40)

    def test_only_ones_own_word_and_a_clear_wish(self) -> None:
        word = self.keep()
        self.assertEqual(self.pause(word, "").status_code, 400)
        self.client.force_login(reader("other"))
        self.pause(word)
        self.assertFalse(word.paused)

    def test_a_word_without_an_answer_waits_for_a_note(self) -> None:
        Entry.objects.using(DATABASE).create(lemma="repen", key="repen", pos="verb")
        args = ["dutch", "repen", "verb"]
        self.assertContains(
            self.client.post(reverse("lexicon:save", args=args), {"intent": "save"}, follow=True), "Write a note"
        )
        word = SavedWord.objects.get()
        self.pause(word, "0")
        self.assertTrue(word.paused)
        note = {"note": "cut into strips", "seen": word.note_version}
        self.assertContains(
            self.client.post(reverse("lexicon:note", args=args), note, headers={"HX-Request": "true"}),
            "first review tomorrow",
        )
        word.refresh_from_db()
        self.assertFalse(word.paused)

    def test_a_note_does_not_resume_a_word_paused_on_purpose(self) -> None:
        word = self.keep()
        self.pause(word)
        note = {"note": "for one novel", "seen": word.note_version}
        self.client.post(reverse("lexicon:note", args=["dutch", "huis", "noun"]), note)
        word.refresh_from_db()
        self.assertEqual((word.paused, word.note), (True, "for one novel"))

    def test_what_makes_an_answer(self) -> None:
        for lemma in ("repen", "raden", "gokken"):
            Entry.objects.using(DATABASE).create(lemma=lemma, key=lemma, pos="verb")
        entry = Entry.objects.using(DATABASE).get(lemma="gokken")
        Gloss.objects.using(DATABASE).create(
            entry=entry, lang=Language.RUSSIAN, text="гадать", position=0, source="t", evidence="reverse"
        )
        MachineTranslation.objects.create(dictionary="dutch", lemma="raden", pos="verb", lang="en", text="guess")
        for lemma, pos, paused in (
            ("huis", "noun", False),
            ("kaaimantaks", "noun", False),  # only its article
            ("raden", "verb", False),
            ("repen", "verb", True),
            ("gokken", "verb", True),  # only an unsure translation
        ):
            with self.subTest(lemma=lemma):
                self.assertEqual(save_word(DUTCH, self.user, lemma, pos).paused, paused)

    def test_a_card_saved_before_with_no_answer_says_so(self) -> None:
        Entry.objects.using(DATABASE).create(lemma="repen", key="repen", pos="verb")
        self.keep("repen", "verb")
        self.assertContains(self.client.get(DUTCH_REVIEW), "Nothing to check this word by yet")


class PageTests(ReviewCase):
    def test_the_article_is_part_of_the_answer(self) -> None:
        self.keep(note="on a sign")
        front, answer = self.client.get(DUTCH_REVIEW).content.decode().split("<details", 1)
        self.assertIn('<span lang="nl">huis</span>', front)
        for hidden in ("lexicon-article", "a house", "дом", "on a sign"):
            self.assertNotIn(hidden, front)
            self.assertIn(hidden, answer)
        self.assertIn('lexicon-article-het">het</span>', answer)
        self.assertIn(reverse("lexicon:word", args=["dutch", "huis", "noun"]), answer)
        self.assertIn("knew it <small>in 2 days</small>", answer)

    def test_googles_translation_stands_in_for_a_missing_one(self) -> None:
        MachineTranslation.objects.create(dictionary="dutch", lemma="tuinhuis", pos="noun", lang="ru", text="беседка")
        self.keep("tuinhuis")
        response = self.client.get(DUTCH_REVIEW)
        self.assertContains(response, "беседка")
        self.assertContains(response, 'href="http://translate.google.com"', html=False)

    def test_a_card_answers_with_sure_translations_only(self) -> None:
        self.keep("pad")
        response = self.client.get(DUTCH_REVIEW)
        self.assertContains(response, "тропа")
        self.assertNotContains(response, "жаба")
        self.assertNotContains(response, "No sure translation")

    def test_a_card_without_a_sure_translation_still_asks_the_article(self) -> None:
        self.keep("kaaimantaks")
        entry = Entry.objects.using(DATABASE).get(lemma="kaaimantaks")
        Gloss.objects.using(DATABASE).create(
            entry=entry, lang=Language.RUSSIAN, text="кайман", position=0, source="t", evidence="inferred"
        )
        response = self.client.get(DUTCH_REVIEW)
        self.assertContains(response, "No sure translation")
        self.assertContains(response, '<span class="lexicon-article')
        self.assertNotContains(response, "кайман")

    def test_an_answer_brings_the_next_card(self) -> None:
        huis = self.keep()
        self.keep("lopen", "verb")
        url = reverse("lexicon:answer", args=["dutch", huis.pk])
        response = self.client.post(url, {"knew": "1", "seen": ""}, headers={"HX-Request": "true"})
        self.assertContains(response, '<span lang="nl">lopen</span>')
        self.assertNotContains(response, "<html")

    def test_without_javascript_an_answer_returns_to_the_page(self) -> None:
        word = self.keep()
        url = reverse("lexicon:answer", args=["dutch", word.pk])
        self.assertRedirects(self.client.post(url, {"knew": "0", "seen": ""}), DUTCH_REVIEW)
        self.assertEqual(Review.objects.get().knew, False)

    def test_bad_requests(self) -> None:
        url = reverse("lexicon:answer", args=["dutch", self.keep().pk])
        self.assertEqual(self.client.post(url, {"knew": "maybe"}).status_code, 400)
        self.assertEqual(self.client.get(url).status_code, 405)
        self.assertEqual(self.client.get("/lexicon/klingon/review/").status_code, 404)
        self.assertFalse(Review.objects.exists())

    def test_a_finished_session_says_when_the_next_word_is_due(self) -> None:
        response = self.client.get(DUTCH_REVIEW)
        self.assertContains(response, NOTHING)
        self.assertNotContains(response, "Next word on")
        self.client.post(reverse("lexicon:save", args=["dutch", "huis", "noun"]), {"intent": "save"})
        self.assertContains(self.client.get(DUTCH_REVIEW), "Next word on Tuesday 15 December")
        self.assertNotContains(self.client.get("/lexicon/dutch/"), "to review")

    def test_every_page_leads_to_the_review_and_counts_the_words_due(self) -> None:
        self.keep()
        self.keep("lopen", "verb")
        self.english_word()
        for page in ("", "?q=huis", "saved/", "review/", "w/huis/noun/"):
            with self.subTest(page=page):
                response = self.client.get(f"/lexicon/dutch/{page}")
                self.assertContains(response, f'href="{DUTCH_REVIEW}">review')
                self.assertContains(response, '<span id="lexicon-due">2</span>', html=True)

    def test_the_count_follows_an_answer_and_a_forgotten_word(self) -> None:
        huis = self.keep()
        lopen = self.keep("lopen", "verb")
        for url, data, left in (
            (reverse("lexicon:answer", args=["dutch", huis.pk]), {"knew": "1", "seen": ""}, "1"),
            (
                reverse("lexicon:forget", args=["dutch", "lopen", "verb"]),
                {"saved": lopen.pk, "version": lopen.version},
                "",
            ),
        ):
            with self.subTest(url=url):
                response = self.client.post(url, data, headers={"HX-Request": "true"})
                self.assertContains(response, f'<span id="lexicon-due" hx-swap-oob="true">{left}</span>', html=True)

    def test_the_saved_page_says_when_the_next_word_is_due(self) -> None:
        saved = "/lexicon/dutch/saved/"
        self.assertNotContains(self.client.get(saved), "Nothing to review today")  # nothing saved
        self.client.post(reverse("lexicon:save", args=["dutch", "huis", "noun"]), {"intent": "save"})
        self.assertContains(self.client.get(saved), "Nothing to review today, next word on Tuesday 15 December.")
        self.keep("lopen", "verb")
        self.assertNotContains(self.client.get(saved), "Nothing to review today")

    def test_a_saved_word_says_when_it_is_first_reviewed(self) -> None:
        save = reverse("lexicon:save", args=["dutch", "huis", "noun"])
        page = reverse("lexicon:word", args=["dutch", "huis", "noun"])
        self.assertNotContains(self.client.get(page), "first review")
        self.assertContains(
            self.client.post(save, {"intent": "save"}, headers={"HX-Request": "true"}), "first review tomorrow"
        )
        word = SavedWord.objects.get()
        for days, said in ((-3, "today"), (0, "today"), (1, "tomorrow"), (20, "on 3 January")):
            with self.subTest(days=days):
                word.due_on = timezone.localdate() + timedelta(days=days)
                word.save()
                self.assertContains(self.client.get(page), f"first review {said}<")
        word.due_on = timezone.localdate()
        word.save()
        self.answer(word, knew=True)
        self.assertNotContains(self.client.get(page), "first review")

    def test_forgetting_a_reviewed_word_asks_first_and_drops_its_history(self) -> None:
        self.answer(self.keep(), knew=True)
        word_url = reverse("lexicon:word", args=["dutch", "huis", "noun"])
        self.assertContains(self.client.get(word_url), "Forget this word and its review history?")
        word = SavedWord.objects.get()
        forget = reverse("lexicon:forget", args=["dutch", "huis", "noun"])
        self.client.post(forget, {"saved": word.pk, "version": word.version})
        self.assertFalse(Review.objects.exists())


class OutcomeTests(ReviewCase):
    """What the page says came of an answer."""

    def said(self, word: SavedWord, knew: bool, seen: str | None = None) -> str:
        word.refresh_from_db()
        url = reverse("lexicon:answer", args=["dutch", word.pk])
        data = {"knew": "1" if knew else "0", "seen": review.stamp(word) if seen is None else seen}
        content = self.client.post(url, data, headers={"HX-Request": "true"}).content.decode()
        found = re.search(r'<span id="lexicon-outcome" hx-swap-oob="innerHTML">(.*?)</span>', content)
        assert found is not None
        return found[1]

    def test_each_answer(self) -> None:
        huis, lopen = self.keep(), self.keep("lopen", "verb")
        self.assertEqual(self.said(huis, knew=False), "huis: again today.")
        self.assertEqual(self.said(lopen, knew=True), "lopen: back in 2 days.")
        self.now += timedelta(minutes=1)
        self.assertEqual(self.said(huis, knew=False), "Last word, try once more.")
        self.assertEqual(self.said(huis, knew=True), "huis: back in 1 day.")

    def test_an_answer_that_is_not_recorded(self) -> None:
        huis = self.keep()
        self.said(huis, knew=False)
        self.assertIn("Nothing recorded", self.said(huis, knew=True, seen=""))
        self.assertEqual(Review.objects.count(), 1)

    def test_answer_returns_the_word_only_if_recorded(self) -> None:
        huis = self.keep()
        self.assertEqual(review.answer(DUTCH, self.user, huis.pk, knew=True, seen=""), huis)
        self.assertIsNone(review.answer(DUTCH, self.user, huis.pk, knew=True, seen=""))


class SpreadTests(TestCase):
    """The migration that brought reviews in (`0006_review`)."""

    def test_words_saved_before_come_up_ten_a_day(self) -> None:
        user = User.objects.create_user("reader")
        for n in range(23):
            SavedWord.objects.create(user=user, dictionary="dutch", lemma=f"woord{n}", pos="noun")
        SavedWord.objects.create(user=user, dictionary="english", lemma="word", pos="noun")
        spread(apps, mock.Mock(connection=connection))
        today = timezone.localdate()
        dutch = SavedWord.objects.filter(dictionary="dutch").order_by("created_at", "id")
        self.assertEqual([(w.due_on - today).days for w in dutch], [1] * 10 + [2] * 10 + [3] * 3)
        self.assertEqual((SavedWord.objects.get(dictionary="english").due_on - today).days, 1)
