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

PAPER, INK, MUTED, ACCENT = "#fdfdfb", "#1a1a18", "#565650", "#a6381f"
COLORS = {name: color for color, name in palette.PRESETS}
type Triple = tuple[float, float, float]


def channels(color: str) -> Triple:
    red, green, blue = (int(color[n : n + 2], 16) / 255 for n in (1, 3, 5))
    return red, green, blue


def linear(rgb: Triple) -> Triple:
    red, green, blue = (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb)
    return red, green, blue


def mixed(color: str, share: float) -> Triple:
    """So much of the colour in the paper (in sRGB; the page's OKLab mixes differ from it by less than we ask for)."""
    red, green, blue = (a * share + b * (1 - share) for a, b in zip(channels(color), channels(PAPER), strict=True))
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
        for (name, color), (label, under) in product(COLORS.items(), COLORS.items()):
            with self.subTest(name, label=label):
                self.assertGreaterEqual(contrast(channels(color), channels(PAPER)), 3)
                self.assertGreaterEqual(contrast(channels(color), mixed(under, 0.05)), 3)

    def test_text_reads_on_every_tint(self) -> None:
        for name, color in COLORS.items():
            with self.subTest(name):
                self.assertGreaterEqual(contrast(channels(INK), mixed(color, 0.45)), 7)  # a bar of the year
                self.assertGreaterEqual(contrast(channels(MUTED), mixed(color, 0.26)), 4.5)  # a block pointed at
                self.assertGreaterEqual(contrast(channels(ACCENT), mixed(color, 0.18)), 4.5)  # a late one

    def test_a_block_stands_out_from_every_label_it_may_lie_on(self) -> None:
        for (name, color), (label, under) in product(COLORS.items(), COLORS.items()):
            with self.subTest(name, label=label):
                # a late block, the faintest of those still to come
                block, ground = oklab(hexed(mixed(color, 0.18))), oklab(hexed(mixed(under, 0.05)))
                self.assertGreaterEqual(math.dist(block, ground), 0.02)  # about where a difference is plain to see

    def test_the_handles_of_labels_look_equally_strong(self) -> None:
        strengths = [contrast(mixed(color, 0.28), mixed(color, 0.05)) for color in COLORS.values()]

        self.assertGreaterEqual(min(strengths), 1.25)
        self.assertLessEqual(max(strengths), 1.55)

    def test_they_can_be_told_apart_and_from_late(self) -> None:
        for (name, color), (other, second) in combinations([*COLORS.items(), ("late", ACCENT)], 2):
            with self.subTest(name, other=other):
                self.assertGreaterEqual(math.dist(oklab(color), oklab(second)), 0.075)


class PickingTests(TestCase):
    def test_a_new_one_is_offered_a_colour_used_least(self) -> None:
        first, second = palette.OFFERED[:2]
        self.assertEqual(SeriesForm()["color"].value(), first)
        make_work(color=first)
        self.assertEqual(LabelForm()["color"].value(), second)
        Label.objects.create(name="Reading", color=second)
        self.assertEqual(SeriesForm()["color"].value(), palette.OFFERED[2])
        self.assertEqual(len(set(palette.OFFERED)), 18)

    def test_only_a_preset_or_the_colour_it_has_can_be_picked(self) -> None:
        old = Series.objects.create(title="Exam", kind="single", start=NOW, duration_minutes=60, color="#ff0000")
        blue = COLORS["Blue"]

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
