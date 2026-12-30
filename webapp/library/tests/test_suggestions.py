from typing import Any
from unittest.mock import patch

from django.test import TestCase
from django.urls import reverse

from library.models import Book, TaskProgress
from library.services.book_search import BookSearch
from library.services.suggestions import for_search, for_title
from webapp.harness import run_tasks

from .factories import make_book
from .test_task_progress import person

GARDEN = "Письма из зимнего сада"


class SuggestionTests(TestCase):
    def setUp(self) -> None:
        self.garden = make_book(title=GARDEN, author="Анна Орлова")
        self.volume = make_book(title="Collected stories", author="Jane Roe")
        self.volume.works.create(title="The long ferry")

    def titles(self, search: str) -> list[str]:
        return [found.title for found in for_search(None, search)]

    def test_transliteration_and_a_work_inside_a_volume(self) -> None:
        self.assertEqual(self.titles("Pisma iz zimnego sada"), [GARDEN])
        (ferry,) = for_search(None, "long ferry")
        self.assertEqual(
            (ferry.title, ferry.in_volume, ferry.book), ("The long ferry", "Collected stories", self.volume)
        )

    def test_every_edition_is_shown_on_its_own(self) -> None:
        other = make_book(title=GARDEN, author="Анна Орлова", publisher="Other")

        self.assertEqual(
            {found.book for found in for_title(None, "Orlova", "Pisma iz zimnego sada")}, {self.garden, other}
        )

    def test_a_shared_word_is_not_enough(self) -> None:
        make_book(title="Demon", author="Somebody Else")

        self.assertEqual(for_title(None, "Fyodor Sologub", "Petty Demon"), [])

    def test_another_title_of_the_author_or_the_same_by_someone_else_is_another_book(self) -> None:
        road = make_book(title="The Road", author="Cormac McCarthy")

        for author, title in (
            ("Cormac McCarthy", "The Passenger"),
            ("Cormac McCarthy", "!!!"),
            ("Jack London", "The Road"),
        ):
            with self.subTest(author=author, title=title):
                self.assertEqual(for_title(None, author, title), [])
        for author in ("McCarthy, C.", ""):
            self.assertEqual([found.book for found in for_title(None, author, "The Road")], [road])

    def test_a_work_is_found_in_a_volume_of_another_name(self) -> None:
        self.assertEqual([found.book for found in for_title(None, "John Doe", "The long ferry")], [self.volume])

    def test_only_the_words_of_a_search_count(self) -> None:
        for search, words in {
            '#own @shelf ~#read #author:"Jane Roe" ferry ~boat #pages<300': "Jane Roe ferry",
            "#own | @shelf": "",
            "~#read|ferry": "ferry",
            "ferry&~boat|harbour": "ferry harbour",
            "~(a (b) c) ferry": "ferry",
            "~'long boat' ferry": "ferry",
            "#title:'The road' x #by:title #desc": "The road x",
            "#about:'grief at sea' ferry": "ferry",
        }.items():
            with self.subTest(search=search):
                self.assertEqual(BookSearch().words(search), words)

    def test_the_empty_result_asks_for_them_later(self) -> None:
        self.client.force_login(person("u"))

        page = self.client.get(reverse("library:book_list"), {"search": "Pisma sada"})
        found = self.client.get(reverse("library:book_suggestions"), {"search": "Pisma sada"})

        self.assertContains(page, reverse("library:book_suggestions"))
        self.assertContains(found, reverse("library:book_detail", args=(self.garden.pk,)))


class AddingWhatIsThereTests(TestCase):
    def setUp(self) -> None:
        self.client.force_login(person("u"))
        self.garden = make_book(title=GARDEN, author="Анна Орлова")

    def post(self, **data: str) -> Any:
        return self.client.post(reverse("library:book_new"), data)

    def test_the_page_offers_the_match_and_adds_when_told(self) -> None:
        response = self.post(title="Pisma iz zimnego sada", author="Anna Orlova")

        self.assertContains(response, "add anyway")
        self.assertContains(response, reverse("library:book_detail", args=(self.garden.pk,)))
        self.assertFalse(TaskProgress.objects.exists())

        self.post(title="Pisma iz zimnego sada", author="Anna Orlova", another_copy="on")
        self.assertTrue(TaskProgress.objects.exists())

    def test_a_title_the_lookup_found_is_noted_after_adding(self) -> None:
        self.post(isbn="9780306406157", collect_missing_attributes="on")
        with (
            patch("library.services.book_creation.BookInfoProvider") as provider,
            patch("library.services.book_creation.refresh_cover"),
            patch("library.services.book_creation.refresh_embedding"),
        ):
            provider.return_value.get_book_info.return_value.as_dict.return_value = {"title": GARDEN}
            run_tasks()

        page = self.client.get(reverse("library:task_detail", args=(TaskProgress.objects.get().pk,)), follow=True)

        self.assertEqual(Book.objects.count(), 2)
        self.assertContains(page, "You may already have this")
