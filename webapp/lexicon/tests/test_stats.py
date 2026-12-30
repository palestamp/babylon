"""What the reviews add up to, and the page that shows it."""

from datetime import date, timedelta

from django.contrib.auth.models import User
from django.urls import reverse
from django.utils import timezone

from lexicon.dictionaries import DUTCH
from lexicon.models import Review, SavedWord
from lexicon.services import stats

from .test_review import ReviewCase

PAGE = "/lexicon/dutch/stats/"


class StatsCase(ReviewCase):
    def add_up(self) -> stats.Stats:
        return stats.stats(DUTCH, self.user)

    def answered(self, word: SavedWord, days_ago: int, *, knew: bool) -> None:
        Review.objects.create(word=word, answered_at=self.now - timedelta(days=days_ago), knew=knew)


class FiguresTests(StatsCase):
    def test_only_a_days_first_answer_counts(self) -> None:
        day = date(2026, 12, 1)
        rows = [(1, day, False), (1, day, True), (2, day, True), (1, day + timedelta(days=3), True)]
        self.assertEqual(
            [(a.word_id, a.gap, a.knew) for a in stats.daily(rows)], [(1, None, False), (2, None, True), (1, 3, True)]
        )

    def test_recall_leaves_out_the_first_review_and_what_is_long_ago(self) -> None:
        word = self.keep()
        for days_ago, knew in ((70, True), (60, False), (20, True), (10, False), (3, True)):
            self.answered(word, days_ago, knew=knew)
        figures = self.add_up()
        self.assertEqual((figures.recall.count, figures.recall.total, figures.recall.percent), (2, 3, 67))
        self.assertEqual(
            [(share.label, share.count, share.total) for share in figures.gaps],
            [
                ("the first review", 1, 1),
                ("within a week", 1, 1),
                ("after 8 to 30 days", 0, 2),
                ("after 1 to 3 months", 1, 1),
            ],
        )

    def test_the_days_reviewed(self) -> None:
        huis, lopen = self.keep(), self.keep("lopen", "verb")
        self.answered(huis, 0, knew=False)
        self.answered(huis, 0, knew=True)
        self.answered(lopen, 0, knew=True)
        self.answered(lopen, 13, knew=True)
        self.answered(huis, 14, knew=True)
        past = self.add_up().past
        self.assertEqual([bar.count for bar in past], [1] + [0] * 12 + [2])
        self.assertEqual((past[-1].day, past[-1].forgotten), (timezone.localdate(), 1))
        self.assertEqual((past[0].height, past[-1].height, past[-1].forgotten_height), (50, 100, 50))

    def test_the_days_coming_count_an_overdue_word_today(self) -> None:
        for lemma, pos, days in (("huis", "noun", -5), ("lopen", "verb", 0), ("groot", "adj", 13)):
            SavedWord.objects.filter(pk=self.keep(lemma, pos).pk).update(
                due_on=timezone.localdate() + timedelta(days=days)
            )
        figures = self.add_up()
        self.assertEqual([bar.count for bar in figures.coming], [2] + [0] * 12 + [1])
        self.assertEqual(figures.due, 2)

    def test_known_now_falls_with_time_and_leaves_out_what_was_just_forgotten(self) -> None:
        huis, lopen = self.keep(), self.keep("lopen", "verb")
        self.keep("groot", "adj")
        self.answer(huis, knew=True)
        self.answer(lopen, knew=False)
        figures = self.add_up()
        self.assertEqual((figures.remembered, figures.reviewed, figures.saved), (1, 2, 3))
        self.answer(lopen, knew=True)
        self.assertEqual(self.add_up().remembered, 2)
        self.now += timedelta(days=3000)
        self.assertLess(self.add_up().remembered, 2)

    def test_a_paused_word_counts_for_what_was_answered_only(self) -> None:
        huis, lopen = self.keep(), self.keep("lopen", "verb")
        for days_ago in (9, 5):
            self.answered(huis, days_ago, knew=False)
        self.answer(huis, knew=True)
        self.answer(lopen, knew=True)
        SavedWord.objects.filter(pk=huis.pk).update(paused=True, due_on=timezone.localdate())
        figures = self.add_up()
        self.assertEqual((figures.saved, figures.active, figures.paused, figures.due), (2, 1, 1, 0))
        self.assertEqual((figures.remembered, figures.reviewed, figures.recall.total), (1, 2, 2))
        self.assertEqual(sum(bar.count for bar in figures.coming), 1)
        self.assertEqual(sum(share.count for share in figures.strengths), 1)
        self.assertEqual([hard.found.entry.lemma for hard in figures.hard], ["huis"])
        self.assertContains(self.client.get(PAGE), "of 1 in review, an estimate; 1 paused")

    def test_words_by_the_time_between_reviews(self) -> None:
        self.keep()
        for lemma, pos, stability in (("lopen", "verb", 7.2), ("groot", "adj", 400.0)):
            SavedWord.objects.filter(pk=self.keep(lemma, pos).pk).update(stability=stability, difficulty=5.0)
        self.assertEqual([share.count for share in self.add_up().strengths], [1, 1, 0, 0, 1])

    def test_words_forgotten_on_more_than_one_day_are_listed(self) -> None:
        huis, lopen = self.keep(), self.keep("lopen", "verb")
        for days_ago in (9, 5, 5):
            self.answered(huis, days_ago, knew=False)
        self.answered(lopen, 5, knew=False)
        self.assertEqual([(hard.found.entry.lemma, hard.times) for hard in self.add_up().hard], [("huis", 2)])

    def test_other_people_languages_and_dropped_words_are_not_counted(self) -> None:
        theirs = SavedWord.objects.create(
            user=User.objects.create_user("other"), dictionary="dutch", lemma="huis", pos="noun"
        )
        for word in (theirs, self.english_word(), self.keep("verdwenen")):
            self.answered(word, 1, knew=False)
        figures = self.add_up()
        self.assertEqual((figures.saved, figures.due, figures.gaps), (0, 0, []))


class StatsPageTests(StatsCase):
    def test_nothing_saved(self) -> None:
        self.assertContains(self.client.get(PAGE), "Nothing to add up yet")

    def test_saved_but_not_reviewed(self) -> None:
        self.keep()
        response = self.client.get(PAGE)
        self.assertContains(response, "No word reviewed yet")
        self.assertContains(response, "Monday 14 December: 1 word<")
        self.assertNotContains(response, "Recalled after a break")
        self.assertContains(response, '<span id="lexicon-due">1</span>', html=True)

    def test_the_figures_are_on_the_page(self) -> None:
        word = self.keep()
        self.answered(word, 9, knew=False)
        self.answered(word, 5, knew=False)
        self.answered(word, 2, knew=True)
        response = self.client.get(PAGE)
        self.assertContains(response, "1 of 2 in 30 days; the aim is 90%")
        self.assertContains(response, "Wednesday 9 December: 1 word, 1 forgotten")
        self.assertContains(response, "2 times")
        self.assertContains(response, reverse("lexicon:word", args=["dutch", "huis", "noun"]))

    def test_the_review_and_the_saved_words_lead_to_it(self) -> None:
        for page in ("review", "saved"):
            self.assertContains(self.client.get(f"/lexicon/dutch/{page}/"), f'href="{PAGE}">stats')
        self.assertEqual(self.client.get("/lexicon/klingon/stats/").status_code, 404)
