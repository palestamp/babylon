"""Query-count budgets of what the timeline page loads: constant however much data there is. When a budget fails after a
legitimate change, raise the ceiling and say why."""

from django.contrib.auth.models import User
from django.urls import reverse

from herodotus.models import Canvas, CanvasSavedSearch, Event, SavedSearch
from webapp.harness import QueryBudgetCase


class HerodotusBudgets(QueryBudgetCase):
    def setUp(self) -> None:
        self.client.force_login(User.objects.create_superuser("owner", password="pw"))
        self.canvas = Canvas.objects.create(name="Wars")
        self.grow(1)

    def grow(self, count: int) -> object:
        """Each round: an event, and a canvas and a saved search, connected to each other and to the first canvas."""
        for _ in range(count):
            n = Event.objects.count()
            Event.objects.create(title=f"War {n}", start_timestamp_iso="1914", end_timestamp_iso="1918")
            search = SavedSearch.objects.create(name=f"Search {n}", query="war")
            for canvas in (self.canvas, Canvas.objects.create(name=f"Canvas {n}")):
                CanvasSavedSearch.objects.create(canvas=canvas, saved_search=search, order=n + 1)
        return None

    def test_the_page(self) -> None:
        # session, user; the canvas used last, its searches, the canvas itself
        self.assert_budget(lambda: self.client.get(reverse("herodotus:timeline")), 6)

    def test_events_of_a_canvas(self) -> None:
        # session, user; the canvas, whether it has searches, the searches; count and page of events
        url = reverse("herodotus:event-list")
        self.assert_budget(lambda: self.client.get(url, {"canvas_id": self.canvas.pk}), 7)

    def test_canvases(self) -> None:
        # session, user; count, canvases; their links, the searches, those searches' canvases
        self.assert_budget(lambda: self.client.get(reverse("herodotus:canvas-list")), 7)

    def test_saved_searches(self) -> None:
        # session, user; count, searches, their canvases
        self.assert_budget(lambda: self.client.get(reverse("herodotus:savedsearch-list")), 5)
