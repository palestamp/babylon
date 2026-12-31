"""The preset colours, measured where the pages paint them (`planner.css`)."""

import math
from itertools import combinations, product
from typing import Any

from django.test import SimpleTestCase, TestCase

from planner import palette
from planner.forms import ImportedSeriesForm, LabelForm, SeriesForm
from planner.models import Label, Series
from planner.services import editing

from .helpers import NOW, make_work

PAPER, TIME, ACCENT = "#fdfdfb", "#363632", "#a6381f"
EDGES = {name: swatch.edge for name, swatch in palette.PRESS.items()}
type Triple = tuple[float, float, float]


def channels(color: str) -> Triple:
    red, green, blue = (int(color[n : n + 2], 16) / 255 for n in (1, 3, 5))
    return red, green, blue


def linear(rgb: Triple) -> Triple:
    red, green, blue = (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb)
    return red, green, blue


def mixed(color: str, share: float, base: str = PAPER) -> Triple:
    """Mix the colour into its background in sRGB, as in planner.css."""
    red, green, blue = (a * share + b * (1 - share) for a, b in zip(channels(color), channels(base), strict=True))
    return red, green, blue


def hexed(rgb: Triple) -> str:
    return "#" + "".join(f"{round(c * 255):02x}" for c in rgb)


def contrast(one: Triple, other: Triple) -> float:
    """WCAG 2: 4.5 for text to read, 3 for a mark to be seen."""
    low, high = sorted(
        0.2126 * red + 0.7152 * green + 0.0722 * blue for red, green, blue in (linear(one), linear(other))
    )
    return (high + 0.05) / (low + 0.05)


def oklab(color: str) -> Triple:
    red, green, blue = linear(channels(color))
    long = math.cbrt(0.4122214708 * red + 0.5363325363 * green + 0.0514459929 * blue)
    middle = math.cbrt(0.2119034982 * red + 0.6806995451 * green + 0.1073969566 * blue)
    short = math.cbrt(0.0883024619 * red + 0.2817188376 * green + 0.6299787005 * blue)
    return (
        0.2104542553 * long + 0.793617785 * middle - 0.0040720468 * short,
        1.9779984951 * long - 2.428592205 * middle + 0.4505937099 * short,
        0.0259040371 * long + 0.7827717662 * middle - 0.808675766 * short,
    )


class PresetTests(SimpleTestCase):
    def test_a_bar_is_seen_on_the_paper_and_on_every_label(self) -> None:
        for (name, color), (label, under) in product(EDGES.items(), EDGES.items()):
            with self.subTest(name, label=label):
                self.assertGreaterEqual(contrast(channels(color), channels(PAPER)), 3)
                self.assertGreaterEqual(contrast(channels(color), mixed(under, 0.05)), 3)

    def test_text_reads_on_every_tint(self) -> None:
        for name, swatch in palette.PRESS.items():
            with self.subTest(name):
                hover = mixed(swatch.edge, 0.06, swatch.fill)
                for text in (TIME, "#782517", "#214369"):  # the time, the pin and the Google mark
                    self.assertGreaterEqual(contrast(channels(text), channels(swatch.fill)), 4.5)
                    self.assertGreaterEqual(contrast(channels(text), hover), 4.5)
                self.assertGreaterEqual(contrast(channels(ACCENT), mixed(swatch.edge, 0.17)), 4.5)

    def test_a_block_stands_out_from_every_label_it_may_lie_on(self) -> None:
        for (name, color), (label, under) in product(EDGES.items(), EDGES.items()):
            with self.subTest(name, label=label):
                ground = oklab(hexed(mixed(under, 0.05)))
                for block in (palette.PRESS[name].fill, hexed(mixed(color, 0.17))):
                    self.assertGreaterEqual(math.dist(oklab(block), ground), 0.02)

    def test_the_handles_of_labels_look_equally_strong(self) -> None:
        strengths = [contrast(mixed(color, 0.258), mixed(color, 0.05)) for color in EDGES.values()]

        self.assertGreaterEqual(min(strengths), 1.25)
        self.assertLessEqual(max(strengths), 1.55)

    def test_they_can_be_told_apart_and_from_late(self) -> None:
        for name, swatch in palette.PRESS.items():
            for color in (swatch.color, swatch.edge):
                self.assertGreaterEqual(math.dist(oklab(color), oklab(ACCENT)), 0.075, name)
        for (name, first), (other, second) in combinations(palette.PRESS.items(), 2):
            with self.subTest(name, other=other):
                self.assertGreaterEqual(math.dist(oklab(first.color), oklab(second.color)), 0.09)
                self.assertGreaterEqual(math.dist(oklab(first.edge), oklab(second.edge)), 0.09)
                self.assertGreaterEqual(math.dist(oklab(first.fill), oklab(second.fill)), 0.04)


class PickingTests(TestCase):
    def test_a_new_one_is_offered_a_colour_used_least(self) -> None:
        first, second = palette.OFFERED[:2]
        self.assertEqual(SeriesForm()["color"].value(), first)
        make_work(color=first)
        self.assertEqual(LabelForm()["color"].value(), second)
        Label.objects.create(name="Reading", color=second)
        self.assertEqual(SeriesForm()["color"].value(), palette.OFFERED[2])
        self.assertEqual(len(set(palette.OFFERED)), 18)

    def test_old_presets_are_selected_and_counted_as_their_press_colours(self) -> None:
        old = Label.objects.create(name="Work", color="#0666C0")
        self.assertEqual(LabelForm(instance=old)["color"].value(), palette.PRESS["Klein"].color)
        self.assertEqual(SeriesForm()["color"].value(), palette.OFFERED[1])
        self.assertEqual(len(palette.PRESETS), 20)
        self.assertEqual(len(palette.BY_COLOR), 40)
        for swatch in palette.PRESS.values():
            self.assertEqual(palette.current(swatch.previous), swatch.color)

    def test_only_a_preset_or_the_colour_it_has_can_be_picked(self) -> None:
        old = Series.objects.create(title="Exam", kind="single", start=NOW, duration_minutes=60, color="#ff0000")
        blue = palette.PRESS["Klein"].color

        def form(row: Series, color: str) -> ImportedSeriesForm:
            data: dict[str, Any] = {"priority": 1, "color": color}
            return ImportedSeriesForm(data, instance=row)

        self.assertInHTML(
            '<input type="radio" name="color" value="#ff0000" checked>', str(ImportedSeriesForm(instance=old)["color"])
        )
        self.assertTrue(form(old, "#ff0000").is_valid())
        self.assertIn("color", form(old, "#00ff00").errors)
        editing.save_series(form(old, blue))
        old.refresh_from_db()
        self.assertEqual(old.color, blue)
        self.assertNotIn("#ff0000", str(ImportedSeriesForm(instance=old)["color"]))
