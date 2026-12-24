"""What a canvas shows: its saved searches, the search language they are written in, and events drawn as markers."""

from typing import Any

from django.contrib.auth.models import User
from django.urls import reverse
from rest_framework.test import APITestCase

from herodotus.models import Canvas, CanvasSavedSearch, Event, EventCanvasOption, SavedSearch

EVENTS = (  # title, description, start, end (none: an instant)
    ("Punic Wars", "Rome against Carthage", "-0263-01-01T00:00", "-0145-12-31T00:00"),
    ("Ides of March", 'Caesar said "et tu"', "-0043-03-15T12:00", ""),
    ("First World War", "", "1914-07-28T00:00", "1918-11-11T11:00"),
    ("Armistice", "ends the war", "1918-11-11T11:00", ""),
    ("Ulysses", "a novel", "1922-02-02T00:00", ""),
)


class HerodotusCase(APITestCase):
    def setUp(self) -> None:
        self.client.force_login(User.objects.create_superuser("owner", password="pw"))
        for title, description, start, end in EVENTS:
            Event.objects.create(
                title=title,
                description=description,
                start_timestamp_iso=start,
                end_timestamp_iso=end,
                event_type=Event.EVENT_TYPE_CONTINUOUS if end else Event.EVENT_TYPE_INSTANT,
            )

    def titles(self, **params: Any) -> list[str]:
        response = self.client.get(reverse("herodotus:event-list"), params)
        self.assertEqual(response.status_code, 200, response.content)
        return [event["title"] for event in response.json()["results"]]


class SearchTests(HerodotusCase):
    def test_the_search_language(self) -> None:
        war, armistice, ulysses = "First World War", "Armistice", "Ulysses"
        for query, found in {
            "war": ["Punic Wars", war, armistice],
            'title:"war"': ["Punic Wars", war],
            'description:"war"': [armistice],
            'war and not title:"punic"': [war, armistice],
            "(punic or novel) and not caesar": ["Punic Wars", ulysses],
            r'"said \"et tu\""': ["Ides of March"],
            "after 1918": [ulysses],
            "after 1918-10": [armistice, ulysses],
            "after 1918-11-11": [ulysses],
            "after 1918-11-11 10:59": [armistice, ulysses],
            "before -44": ["Punic Wars"],
            "before 1914-07-28 00:01 and after 1": [war],
            "between 1918-11-11 and 1922": [war, armistice],  # up to the first moment of 1922
            "between 1918-11-11 and 1922-02-03": [war, armistice, ulysses],
            "between 1919 and 1921": [],
            "1922-02": [ulysses],
            "1922-02-02": [ulysses],
            "1918-11-11 11:00": [war, armistice],
            "after 1918-13": [],  # no such month
            "before 1918-13": [],
            "between 1918-13 and 1922": [],
            "1918-13": [],
        }.items():
            with self.subTest(query=query):
                self.assertEqual(self.titles(search=query), found)

    def test_a_search_that_cannot_be_read_shows_everything_and_is_logged(self) -> None:
        with self.assertLogs("herodotus.query_parser", "WARNING"):
            self.assertEqual(len(self.titles(search='title:"never closed')), len(EVENTS))

    def test_a_wide_view_leaves_out_short_events(self) -> None:
        century = 100 * 365 * 24 * 60
        self.assertEqual(
            self.titles(start_date="-0500-01-01T00:00", end_date="2000-01-01T00:00", min_duration_min=century),
            ["Punic Wars", "Ides of March", "Armistice", "Ulysses"],  # an instant has no length to be too short
        )

    def test_bad_parameters_are_refused(self) -> None:
        cases: tuple[dict[str, str], ...] = (
            {"canvas_id": "x"},
            {"start_date": "yesterday"},
            {"start_date": "2000-01-01", "end_date": "1900-01-01"},
            {"canvas_id": "1", "search": "war"},
        )
        for params in cases:
            with self.subTest(params=params):
                self.assertEqual(self.client.get(reverse("herodotus:event-list"), params).status_code, 400)


class CanvasTests(HerodotusCase):
    def setUp(self) -> None:
        super().setUp()
        self.canvas = Canvas.objects.create(name="Wars")
        self.other = Canvas.objects.create(name="Books")

    def test_a_canvas_joins_what_its_searches_find(self) -> None:
        self.assertEqual(self.titles(canvas_id=self.canvas.pk), [])
        for order, query in enumerate(("novel", 'title:"war"'), 1):
            search = SavedSearch.objects.create(name=query, query=query)
            CanvasSavedSearch.objects.create(canvas=self.canvas, saved_search=search, order=order)

        self.assertEqual(self.titles(canvas_id=self.canvas.pk), ["Punic Wars", "First World War", "Ulysses"])
        self.assertEqual(self.titles(canvas_id=self.other.pk), [])

    def test_a_saved_search_is_made_moved_and_kept_whole(self) -> None:
        url = reverse("herodotus:savedsearch-list")
        data = {"name": " Wars ", "query": "war", "canvases": [self.canvas.pk]}
        created = self.client.post(url, data, format="json")
        self.assertEqual(created.status_code, 201, created.content)
        search = SavedSearch.objects.get()
        self.assertEqual((search.name, list(search.canvases.all())), ("Wars", [self.canvas]))

        detail = reverse("herodotus:savedsearch-detail", args=[search.pk])
        self.assertEqual(self.client.patch(detail, {"query": "novel"}, format="json").status_code, 200)
        self.assertEqual(self.titles(canvas_id=self.canvas.pk), ["Ulysses"])
        self.assertEqual(self.client.patch(detail, {"canvases": [self.other.pk]}, format="json").status_code, 200)
        self.assertEqual(list(search.canvases.all()), [self.other])

        for address, bad in ((url, {**data, "name": "  "}), (reverse("herodotus:canvas-list"), {"name": "  "})):
            self.assertEqual(self.client.post(address, bad, format="json").status_code, 400)

    def test_an_event_is_a_marker_on_one_canvas_only(self) -> None:
        search = SavedSearch.objects.create(name="Books", query="novel")
        event = Event.objects.get(title="Ulysses")
        for canvas in (self.canvas, self.other):
            CanvasSavedSearch.objects.create(canvas=canvas, saved_search=search, order=1)

        def drawn(canvas: Canvas) -> str:
            response = self.client.get(reverse("herodotus:event-list"), {"canvas_id": canvas.pk})
            return str(response.json()["results"][0]["rendering_type"])

        def draw_as(rendering_type: str) -> int:
            url = reverse("herodotus:event-set-rendering-type", args=[event.pk, self.canvas.pk])
            return self.client.post(url, {"rendering_type": rendering_type}, format="json").status_code

        for rendering_type in ("marker", "marker", "event", "marker"):
            self.assertEqual(draw_as(rendering_type), 200)
            self.assertEqual((drawn(self.canvas), drawn(self.other)), (rendering_type, "event"))
        self.assertEqual(draw_as("banner"), 400)

        remove = reverse("herodotus:event-remove-rendering-type", args=[event.pk, self.canvas.pk])
        self.assertEqual([self.client.delete(remove).status_code for _ in range(2)], [200, 404])
        self.assertFalse(EventCanvasOption.objects.exists())
