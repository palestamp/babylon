"""The pages use one word for each thing ("Wording" in the planner's CLAUDE.md): never the code's own names."""

import re
from html.parser import HTMLParser

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from planner.models import Label, Series
from planner.services.scheduler import replan

from .helpers import FrozenClockMixin, at, make_chain, make_work

CODE_NAMES = re.compile(r"\b(chains?|series|occurrences?|(un)?pin(ned|s)?|rrule)\b", re.IGNORECASE)
ASKED_FOR = {"Next occurrence"}  # a column head of docs/planner-copy.md
READ_ALOUD = {"title", "aria-label", "placeholder", "hx-confirm"}


class Words(HTMLParser):
    """What a page says: its text, and the attributes that are shown or read aloud."""

    def __init__(self, page: str) -> None:
        super().__init__()
        self.said: list[str] = []
        self.silent = False
        self.feed(page)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.silent = tag in ("script", "style")
        self.said += [value for name, value in attrs if name in READ_ALOUD and value]

    def handle_endtag(self, tag: str) -> None:
        self.silent = False

    def handle_data(self, data: str) -> None:
        if not self.silent and data.strip():
            self.said.append(data.strip())


@override_settings(GOOGLE_WORK_CALENDAR_ID="work@example.com")
class WordingTests(FrozenClockMixin, TestCase):
    def test_the_pages_never_use_the_names_of_the_code(self) -> None:
        self.client.force_login(get_user_model().objects.create_superuser("reader"))
        project, event = make_chain(2, draining=True), make_work()
        further = event.times.create(start=at(12, 12, 10), duration_minutes=60, rrule="FREQ=WEEKLY")
        trips = Label.objects.create(name="Trips")
        make_chain(1, label=trips, title="Garden")  # a label without times: nothing fits
        replan()
        assert project.label is not None
        pages = [
            reverse("planner:week"),
            reverse("planner:year"),
            reverse("planner:year") + "?month=2040-01",  # nothing there
            reverse("planner:settings"),
            reverse("planner:series_list"),
            reverse("planner:series_list") + "?view=availability",
            reverse("planner:series_list") + "?view=priorities",
            reverse("planner:series_new"),
            reverse("planner:label_new"),
            reverse("planner:label_edit", args=[trips.pk]),
            reverse("planner:label_edit", args=[project.label.pk]),
            reverse("planner:label_time_edit", args=[project.label.times.get().pk]),
            reverse("planner:event_time_new", args=[event.pk]),
            reverse("planner:event_time_edit", args=[further.pk]),
            reverse("planner:step_edit", args=[project.steps.get(position=1).pk]),
            *(reverse("planner:series_detail", args=[series.pk]) for series in Series.objects.all()),
            *(reverse("planner:series_edit", args=[series.pk]) for series in (project, event)),
        ]
        for page in pages:
            with self.subTest(page):
                said = Words(self.client.get(page).content.decode()).said
                named = [words for words in said if CODE_NAMES.search(words) and words not in ASKED_FOR]
                self.assertEqual(named, [])
