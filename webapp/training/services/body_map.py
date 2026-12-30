"""The body map's drawing: a front and a back figure made of muscle areas, shaded by how recovered each one is. There
is a drawing per body (`DRAWINGS`, keyed like `Profile.Body`); each person's maps draw theirs.

A drawing's shapes live in an SVG next to this module, one path per area, each named by its `data-muscle`: both
figures share one coordinate space, the front left of the drawing's `split` and the back right of it. `NAMES` maps
those names onto our muscles (several onto one: upper and lower chest are the chest, the obliques count with the abs,
the traps are the upper back), and a drawing may name an area of one view differently (`renamed`); an area named but
not mapped (the head) is drawn as plain figure, never shaded."""

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from xml.etree import ElementTree

NAMES = {
    "upper-chest": "chest",
    "lower-chest": "chest",
    "front-delts": "front_delts",
    "side-delts": "side_delts",
    "rear-delts": "rear_delts",
    "biceps": "biceps",
    "triceps": "triceps",
    "forearms": "forearms",
    "abs": "abs",
    "obliques": "abs",
    "traps": "upper_back",
    "lats": "lats",
    "lower-back": "lower_back",
    "glutes": "glutes",
    "quads": "quads",
    "hamstrings": "hamstrings",
    "calves": "calves",
}
UNMAPPED = {"head"}  # drawn, never shaded
VIEWS = ("front", "back")
_SVG = "{http://www.w3.org/2000/svg}"


UNKNOWN = "none"  # the level of a muscle with nothing to estimate from


@dataclass(frozen=True)
class Drawing:
    file: str  # next to this module
    split: float  # the x between the figures
    boxes: dict[str, str]  # each figure's viewBox, by view
    renamed: dict[tuple[str, str], str] = field(default_factory=dict)  # (view, data-muscle): muscle, over NAMES


MALE = "male"
DRAWINGS = {
    MALE: Drawing("body_male.svg", 260, {"front": "-51 -14 320 614", "back": "266 -14 320 614"}),
    # the female drawing has no front delts: its front shoulder is tagged side delts, which show on its back
    "female": Drawing(
        "body_female.svg",
        300,
        {"front": "-51 -14 320 614", "back": "336 -14 320 614"},
        renamed={("front", "side-delts"): "front_delts"},
    ),
}

Areas = dict[str, list[tuple[str | None, str]]]  # {view: [(muscle or None, path), ...]}


def _load(drawing: Drawing) -> Areas:
    views: Areas = {view: [] for view in VIEWS}
    for path in ElementTree.parse(Path(__file__).with_name(drawing.file)).getroot().iter(f"{_SVG}path"):
        d = path.get("d", "")
        start = re.match(r"M\s*(-?[\d.]+)", d)
        view = "front" if start and float(start.group(1)) < drawing.split else "back"
        name = path.get("data-muscle", "")
        views[view].append((drawing.renamed.get((view, name), NAMES.get(name)), d))
    return views


AREAS = {body: _load(drawing) for body, drawing in DRAWINGS.items()}  # read once, at import

# The shapes grouped per view and muscle, each group drawn once a page (`partials/body_map_defs.html`) and placed
# by reference (`<use>`) in every map, so a page of many maps carries the shapes once: {body: {view: [(id, muscle,
# paths)]}}. A page draws one body, so the ids need not name it.
PLAIN = "plain"
GROUPS: dict[str, dict[str, list[tuple[str, str | None, list[str]]]]] = {
    body: {
        view: [
            (f"body-{view}-{(muscle or PLAIN).replace('_', '-')}", muscle, [d for m, d in areas if m == muscle])
            for muscle in dict.fromkeys(m for m, _ in areas)
        ]
        for view, areas in views.items()
    }
    for body, views in AREAS.items()
}


@dataclass(frozen=True)
class Area:
    ref: str  # the id of its group of shapes
    muscle: str | None
    level: int | str  # 0 ready (or not worked) .. 4, or `UNKNOWN`; 0 for plain figure
    title: str


@dataclass(frozen=True)
class Figure:
    view: str
    box: str  # the SVG viewBox
    areas: list[Area]


def figure(body: str, view: str, levels: Mapping[str, int | str], titles: dict[str, str]) -> Figure:
    """One view of `body`'s drawing, shaded by `levels` and titled by `titles` (both keyed by muscle)."""
    areas = [
        Area(ref, muscle, levels.get(muscle, 0), titles.get(muscle, "")) if muscle else Area(ref, None, 0, "")
        for ref, muscle, _ in GROUPS[body][view]
    ]
    return Figure(view, DRAWINGS[body].boxes[view], areas)


def figures(body: str, levels: Mapping[str, int | str], titles: dict[str, str]) -> list[Figure]:
    """Both views of `body`'s drawing."""
    return [figure(body, view, levels, titles) for view in VIEWS]
