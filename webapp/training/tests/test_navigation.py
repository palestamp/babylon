"""Which tab, and which of training's pages under it, each page belongs to."""

import re

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from training.models import CheckIn
from training.services.sessions import start_session

from .factories import lifter, make_program, make_workout


class NavigationTests(TestCase):
    def test_every_page_marks_its_place(self) -> None:
        me = lifter()
        self.client.force_login(me)
        workout = make_workout(make_program(), "A")
        session = start_session(me, workout, now=timezone.now())
        check_in = CheckIn.objects.create(user=me, day=timezone.localdate(), weight=80)
        for name, args, tab, page in (
            ("home", [], "training", "today"),
            ("session", [session.pk], "training", "today"),
            ("plan", [], "training", "plan"),
            ("workout", [workout.pk], "training", "plan"),
            ("muscles", [], "training", "training load"),
            ("exercises", [], "training", "exercises"),
            ("meals", [], "macros", None),
            ("stats", [], "stats", None),
            ("measurements", [], "measurements", None),
            ("measurements_new", [], "measurements", None),
            ("measurements_edit", [check_in.pk], "measurements", None),
        ):
            with self.subTest(page=name):
                html = self.client.get(reverse(f"training:{name}", args=args)).content.decode()
                self.assertEqual(re.findall(r'class="nav-link active"[^>]*>([^<]+)<', html), [tab])
                self.assertEqual(re.findall(r'aria-current="page">([^<]+)<', html), [page] if page else [])
