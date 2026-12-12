"""The body map's drawing: a front and a back figure made of muscle areas, shaded by how recovered each one is.

The shapes live in `body_map.svg` next to this module, one path per area, each named by its `data-muscle`: both
figures share one coordinate space, the front left of x = 260 and the back right of it. `NAMES` maps those names onto
our muscles (several onto one: upper and lower chest are the chest, the obliques count with the abs, the traps are
the upper back); an area named but not mapped (the head) is drawn as plain figure, never shaded."""

import re
from dataclasses import dataclass
from pathlib import Path
from xml.etree import ElementTree

SOURCE = Path(__file__).with_name("body_map.svg")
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
BOXES = {"front": "-51 -14 320 614", "back": "266 -14 320 614"}  # each figure's viewBox
_SPLIT = 260  # the x between the figures
_SVG = "{http://www.w3.org/2000/svg}"


def _load() -> dict[str, list[tuple[str | None, str]]]:
    views: dict[str, list[tuple[str | None, str]]] = {view: [] for view in BOXES}
    for path in ElementTree.parse(SOURCE).getroot().iter(f"{_SVG}path"):
        d = path.get("d", "")
        start = re.match(r"M\s*(-?[\d.]+)", d)
        view = "front" if start and float(start.group(1)) < _SPLIT else "back"
        views[view].append((NAMES.get(path.get("data-muscle", "")), d))
    return views


VIEWS = _load()  # read once, at import

# The shapes grouped per view and muscle, each group drawn once a page (`partials/body_map_defs.html`) and placed
# by reference (`<use>`) in every map, so a page of many maps carries the shapes once: [(id, muscle, paths)].
PLAIN = "plain"
GROUPS: dict[str, list[tuple[str, str | None, list[str]]]] = {
    view: [
        (f"body-{view}-{(muscle or PLAIN).replace('_', '-')}", muscle, [d for m, d in areas if m == muscle])
        for muscle in dict.fromkeys(m for m, _ in areas)
    ]
    for view, areas in VIEWS.items()
}


@dataclass(frozen=True)
class Area:
    ref: str  # the id of its group of shapes
    muscle: str | None
    level: int  # 0 ready (or not worked) .. 4; 0 for plain figure
    title: str


@dataclass(frozen=True)
class Figure:
    view: str
    box: str  # the SVG viewBox
    areas: list[Area]


def figure(view: str, levels: dict[str, int], titles: dict[str, str]) -> Figure:
    """One view, shaded by `levels` and titled by `titles` (both keyed by muscle)."""
    areas = [
        Area(ref, muscle, levels.get(muscle, 0), titles.get(muscle, "")) if muscle else Area(ref, None, 0, "")
        for ref, muscle, _ in GROUPS[view]
    ]
    return Figure(view, BOXES[view], areas)


def figures(levels: dict[str, int], titles: dict[str, str]) -> list[Figure]:
    """Both views."""
    return [figure(view, levels, titles) for view in BOXES]
