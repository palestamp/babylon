"""The body each person's maps draw: a drawing per body, read from its SVG, and the choice of it."""

import re
from pathlib import Path
from xml.etree import ElementTree

from django.test import TestCase
from django.urls import reverse

from training.models import Profile
from training.services import body_map
from training.services.common import TrainingError
from training.services.profile import body_of, set_body

from .factories import lifter

SVG = "{http://www.w3.org/2000/svg}"


class DrawingTests(TestCase):
    def test_there_is_a_drawing_for_every_body(self) -> None:
        self.assertEqual(set(body_map.DRAWINGS), set(Profile.Body.values))

    def test_every_area_is_a_known_name_and_lies_inside_its_figure(self) -> None:
        for body, drawing in body_map.DRAWINGS.items():
            root = ElementTree.parse(Path(body_map.__file__).with_name(drawing.file)).getroot()
            for path in root.iter(f"{SVG}path"):
                name, d = path.get("data-muscle", ""), path.get("d", "")
                start = re.match(r"M\s*(-?[\d.]+)", d)
                assert start is not None
                x = float(start.group(1))
                view = "front" if x < drawing.split else "back"
                left, _, width, _ = (float(n) for n in drawing.boxes[view].split())
                with self.subTest(body=body, name=name, x=x):
                    self.assertIn(name, set(body_map.NAMES) | body_map.UNMAPPED)
                    self.assertTrue(left <= x <= left + width)

    def test_the_female_front_shoulder_is_the_front_delts(self) -> None:
        views = body_map.AREAS["female"]
        front = {m for m, _ in views["front"]}
        back = {m for m, _ in views["back"]}

        self.assertIn("front_delts", front)
        self.assertNotIn("side_delts", front)
        self.assertIn("side_delts", back)


class ProfileTests(TestCase):
    def test_a_person_draws_the_male_figure_until_they_choose(self) -> None:
        self.assertEqual(body_of(lifter()), "male")
        self.assertFalse(Profile.objects.exists())  # reading never writes

    def test_choosing_a_figure_is_one_persons(self) -> None:
        set_body(lifter("her"), "female")
        set_body(lifter("her"), "female")  # again: still one row

        self.assertEqual((body_of(lifter("her")), body_of(lifter())), ("female", "male"))
        self.assertEqual(Profile.objects.count(), 1)

    def test_only_a_known_body(self) -> None:
        with self.assertRaises(TrainingError):
            set_body(lifter(), "robot")


class BodyViewTests(TestCase):
    def setUp(self) -> None:
        self.client.defaults["HTTP_HOST"] = "127.0.0.1"
        self.client.force_login(lifter())

    def female_shape(self) -> str:
        return body_map.AREAS["female"]["front"][0][1]

    def test_choosing_the_female_figure_draws_it_on_every_map(self) -> None:
        response = self.client.post(reverse("training:body"), {"body": "female"})

        self.assertRedirects(response, reverse("training:muscles"))
        for page in ("muscles", "plan"):
            with self.subTest(page=page):
                self.assertContains(self.client.get(reverse(f"training:{page}")), self.female_shape())
        muscles = self.client.get(reverse("training:muscles"))
        self.assertContains(muscles, 'value="female" aria-describedby="body-choice"')
        self.assertRegex(muscles.content.decode(), r'value="female"[^>]*btn-primary[^>]*aria-pressed="true"')

    def test_the_male_figure_is_drawn_until_then(self) -> None:
        response = self.client.get(reverse("training:muscles"))

        self.assertNotContains(response, self.female_shape())
        self.assertContains(response, body_map.AREAS["male"]["front"][0][1])

    def test_an_unknown_body_is_refused_with_a_message(self) -> None:
        response = self.client.post(reverse("training:body"), {"body": "robot"}, follow=True)

        self.assertContains(response, "Choose the male or the female figure.")
        self.assertFalse(Profile.objects.exists())
