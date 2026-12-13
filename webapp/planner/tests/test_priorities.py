from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from planner.models import Series
from planner.services import priorities

from .helpers import make_chain, make_work


def series(title: str, priority: int) -> Series:
    return Series.objects.create(
        title=title, kind=Series.Kind.CHAIN, priority=priority, window_start=None, window_end=None
    )


def rows() -> list[list[str]]:
    return [[s.title for s in row] for row in priorities.levels()]


class LevelTests(TestCase):
    def setUp(self) -> None:
        self.a = series("A", 100)
        self.b = series("B", 10)
        self.c = series("C", 10)
        self.d = series("D", 3)

    def test_rows_are_the_distinct_priorities_highest_first(self) -> None:
        self.assertEqual(rows(), [["A"], ["B", "C"], ["D"]])

    def test_joining_a_row_makes_equals_and_closes_the_gap_it_left(self) -> None:
        priorities.place(self.a, join=2)  # A goes down to D's row; its own row disappears

        self.assertEqual(rows(), [["B", "C"], ["A", "D"]])  # the older is listed first
        self.assertEqual(sorted(Series.objects.values_list("priority", flat=True)), [1, 1, 2, 2])

    def test_a_new_row_between_rows(self) -> None:
        priorities.place(self.d, gap=1)  # between A and the B, C row

        self.assertEqual(rows(), [["A"], ["D"], ["B", "C"]])
        self.assertEqual(
            [self.a.pk, self.d.pk, self.b.pk], [s.pk for s in Series.objects.order_by("-priority", "title")[:3]]
        )

    def test_leaving_a_shared_row_for_the_bottom(self) -> None:
        priorities.place(self.b, gap=3)

        self.assertEqual(rows(), [["A"], ["C"], ["D"], ["B"]])

    def test_the_levels_are_numbered_densely_from_one(self) -> None:
        priorities.place(self.c, gap=0)

        self.assertEqual(sorted(set(Series.objects.values_list("priority", flat=True))), [1, 2, 3, 4])
        self.assertEqual(Series.objects.get(pk=self.c.pk).priority, 4)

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
        self.page_url = reverse("planner:settings")  # the page that shows them
        self.a, self.b = series("A", 5), series("B", 5)

    def test_the_settings_page_shows_rows_and_levels_as_its_own_block(self) -> None:
        page = self.client.get(self.page_url)

        self.assertContains(page, 'id="priorities"')
        self.assertContains(page, 'id="settings"')
        self.assertContains(page, "level 1")
        self.assertContains(page, "highest")
        self.assertContains(page, 'draggable="true"', count=2)

    def test_dropping_on_a_gap_makes_a_row_of_its_own(self) -> None:
        self.client.post(self.url, {"series": self.b.pk, "join": "", "gap": "0"})

        self.assertEqual(rows(), [["B"], ["A"]])

    def test_the_arrow_buttons_join_the_adjacent_row(self) -> None:
        self.client.post(self.url, {"series": self.b.pk, "join": "", "gap": "1"})  # B alone at the bottom
        page = self.client.get(self.page_url)
        self.client.post(self.url, {"series": self.b.pk, "join": "0"})  # ... and up again

        self.assertContains(page, "move B up one level")
        self.assertNotContains(page, "move B down one level")
        self.assertEqual(rows(), [["A", "B"]])

    def test_a_series_on_a_shared_row_can_take_a_level_of_its_own(self) -> None:
        page = self.client.get(self.page_url)
        self.assertContains(page, "own level", count=2)  # both A and B share the row

        self.client.post(self.url, {"series": self.a.pk, "join": "", "gap": "1"})

        self.assertEqual(rows(), [["B"], ["A"]])
        self.assertNotContains(self.client.get(self.page_url), "own level")

    def test_nonsense_is_refused_politely(self) -> None:
        response = self.client.post(self.url, {"series": self.a.pk, "join": "x", "gap": ""}, follow=True)

        self.assertContains(response, "not a place on the list")
        self.assertEqual(self.client.post(self.url, {"series": 9999, "join": "0"}).status_code, 404)

    def test_the_old_page_leads_to_the_settings_block(self) -> None:
        response = self.client.get(self.url)

        self.assertRedirects(response, self.page_url + "#priorities", fetch_redirect_response=False)

    def test_login_is_required(self) -> None:
        self.client.logout()

        self.assertEqual(self.client.get(self.page_url).status_code, 302)
