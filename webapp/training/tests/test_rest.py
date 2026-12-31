"""The rest timer: when the server says a rest starts, and how long the person rests."""

import json
from datetime import timedelta
from typing import Any

from django.test import TestCase
from django.urls import reverse

from training.models import Profile
from training.services.profile import body_of, rest_of, set_body
from training.services.sessions import finish_session, start_session, swap_exercise

from .factories import WORK_6_8, day, lifter, make_exercise, make_program, make_workout


class RestCase(TestCase):
    def setUp(self) -> None:
        self.client.defaults["HTTP_HOST"] = "127.0.0.1"
        self.me = lifter()
        self.client.force_login(self.me)
        workout = make_workout(make_program(), "A", [(make_exercise("Bankdrücken"), [WORK_6_8] * 2)])
        self.session = start_session(self.me, workout, now=day(0))
        self.item = self.session.exercises.get()
        self.second = self.item.sets.last()
        assert self.second is not None

    def events(self, name: str, **data: Any) -> dict[str, Any]:
        assert self.second is not None
        response = self.client.post(reverse(f"training:{name}", args=[self.second.pk]), data)
        self.assertEqual(response.status_code, 200)
        found: dict[str, Any] = json.loads(response.headers.get("HX-Trigger", "{}"))
        return found


class WhenItStartsTests(RestCase):
    def test_a_set_newly_done_starts_it_and_a_correction_does_not(self) -> None:
        assert self.second is not None
        started = self.events("set_log", reps="8", weight="60")

        self.assertEqual(started, {"training-set-done": {"set": self.second.pk, "name": "Bankdrücken, set 2"}})
        self.assertEqual(self.events("set_log", reps="7", weight="60"), {})
        self.assertEqual(self.events("set_unlog"), {"training-set-undone": {"set": self.second.pk}})
        self.assertIn("training-set-done", self.events("set_log", reps="8", weight="60"))

    def test_what_was_not_saved_starts_nothing(self) -> None:
        self.assertEqual(self.events("set_log", reps="", weight="60"), {})
        shown = self.item.exercise_id
        swap_exercise(self.item, make_exercise("Dip"))
        self.assertEqual(self.events("set_log", reps="8", weight="60", exercise=shown), {})

    def test_a_set_filled_in_after_the_visit_starts_nothing(self) -> None:
        finish_session(self.session, now=day(0) + timedelta(hours=1))

        self.assertEqual(self.events("set_log", reps="8", weight="60"), {})


class ChoosingTests(RestCase):
    def choose(self, rest: str) -> int:
        return self.client.post(reverse("training:rest"), {"rest": rest}).status_code

    def test_it_is_off_until_chosen_and_is_each_persons_own(self) -> None:
        self.assertIsNone(rest_of(self.me))
        set_body(self.me, Profile.Body.FEMALE)

        self.assertEqual(self.choose("90"), 204)

        self.assertEqual((rest_of(self.me), body_of(self.me)), (90, Profile.Body.FEMALE))
        self.assertIsNone(rest_of(lifter("her")))
        page = self.client.get(reverse("training:session", args=[self.session.pk]))
        self.assertContains(page, '<option value="90" selected>1:30</option>')
        self.choose("")
        self.assertIsNone(rest_of(self.me))

    def test_another_length_is_refused(self) -> None:
        self.assertEqual(self.choose("7"), 400)
        self.assertIsNone(rest_of(self.me))

    def test_a_finished_session_has_no_timer(self) -> None:
        finish_session(self.session, now=day(0) + timedelta(hours=1))

        page = self.client.get(reverse("training:session", args=[self.session.pk]))

        self.assertNotContains(page, "restTimer")
