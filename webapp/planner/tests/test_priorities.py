from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from planner.models import Series
from planner.services import priorities
from planner.templatetags.planner_colors import series_edge

from .helpers import fresh, make_chain, make_work


def series(title: str, priority: int) -> Series:
    return Series.objects.create(title=title, kind=Series.Kind.CHAIN, priority=priority)


def rows() -> list[list[str]]:
    return [[s.title for s in row] for row in priorities.levels()]


# what it shows, which series goes where, the rows then (before: A, then B and C, then D)
PLACES: list[tuple[str, str, dict[str, int], list[list[str]]]] = [
    ("joining a row closes the gap it left", "A", {"join": 2}, [["B", "C"], ["A", "D"]]),  # the older first
    ("a new row between rows", "D", {"gap": 1}, [["A"], ["D"], ["B", "C"]]),
    ("a new row at the bottom", "B", {"gap": 3}, [["A"], ["C"], ["D"], ["B"]]),
    ("a new row on top", "C", {"gap": 0}, [["C"], ["A"], ["B"], ["D"]]),
]


class LevelTests(TestCase):
    def setUp(self) -> None:
        self.a = series("A", 100)
        self.b = series("B", 10)
        self.c = series("C", 10)
        self.d = series("D", 3)

    def test_rows_are_the_distinct_priorities_highest_first(self) -> None:
        self.assertEqual(rows(), [["A"], ["B", "C"], ["D"]])

    def test_placing_a_series(self) -> None:
        for name, title, place, expected in PLACES:
            with fresh(self, name):
                priorities.place(Series.objects.get(title=title), **place)

                self.assertEqual(rows(), expected)
                levels = set(Series.objects.values_list("priority", flat=True))
                self.assertEqual(levels, set(range(1, len(expected) + 1)))  # numbered densely

    def test_putting_a_series_where_it_already_is_changes_nothing(self) -> None:
        priorities.place(self.a, gap=0)
        priorities.place(self.a, gap=1)
        priorities.place(self.a, join=0)

        self.assertEqual(rows(), [["A"], ["B", "C"], ["D"]])

    def test_bad_arguments_are_refused(self) -> None:
        for kwargs in ({}, {"join": 0, "gap": 0}, {"join": 9}, {"gap": 9}, {"join": -1}):
            with self.subTest(kwargs), self.assertRaises(ValueError):
                priorities.place(self.a, **kwargs)

    def test_the_plan_follows_the_new_order(self) -> None:
        low, high = make_chain(1, title="Low", priority=1), make_chain(1, title="High", priority=2)
        make_work()

        priorities.place(low, gap=0)  # now above everything

        low_start, high_start = low.steps.get().start, high.steps.get().start
        assert low_start is not None and high_start is not None
        self.assertLess(low_start, high_start)


class PriorityPageTests(TestCase):
    def setUp(self) -> None:
        self.client.defaults["HTTP_HOST"] = "127.0.0.1"
        self.client.force_login(get_user_model().objects.create_superuser("u", password="p"))
        self.url = reverse("planner:priorities")  # where the moves are posted
        self.page_url = reverse("planner:series_list") + "?view=priorities"  # the page that shows them
        self.a, self.b = series("A", 5), series("B", 5)

    def test_the_settings_page_shows_rows_and_levels_as_its_own_block(self) -> None:
        page = self.client.get(self.page_url)

        self.assertContains(page, 'id="priorities"')
        self.assertNotContains(page, 'id="settings"')
        self.assertNotContains(page, "level 1")
        self.assertContains(page, "Highest priority")
        for item in (self.a, self.b):  # each with a bar of its colour, and moved only by dragging (or the keyboard)
            bar = f'data-series="{item.pk}" style="--series: {series_edge(item.color)}"'
            self.assertContains(page, bar)
        self.assertNotContains(page, 'class="btn')

    def test_dropping_on_a_gap_makes_a_row_of_its_own(self) -> None:
        self.client.post(self.url, {"series": self.b.pk, "join": "", "gap": "0"})

        self.assertEqual(rows(), [["B"], ["A"]])

    def test_dropping_on_a_row_joins_it(self) -> None:
        self.client.post(self.url, {"series": self.b.pk, "join": "", "gap": "1"})  # B alone at the bottom
        self.assertEqual(rows(), [["A"], ["B"]])

        self.client.post(self.url, {"series": self.b.pk, "join": "0", "gap": ""})

        self.assertEqual(rows(), [["A", "B"]])

    def test_nonsense_is_refused_politely(self) -> None:
        response = self.client.post(self.url, {"series": self.a.pk, "join": "x", "gap": ""}, follow=True)

        self.assertContains(response, "Choose a row in the list.")
        self.assertEqual(self.client.post(self.url, {"series": 9999, "join": "0"}).status_code, 404)

    def test_the_old_page_leads_to_the_settings_block(self) -> None:
        response = self.client.get(self.url)

        self.assertRedirects(response, self.page_url, fetch_redirect_response=False)
