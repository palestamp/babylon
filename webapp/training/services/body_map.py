"""The body map's drawing: a front and a back figure, each a set of straight-edged areas (the app's ink-on-paper
look), one or more per muscle. Areas are drawn on the figure's left half (x from 60 to 120 in a 120 x 250 box)
and mirrored; areas that are no muscle tracked here (head, hands, joints) are drawn as the plain figure."""

from dataclasses import dataclass

WIDTH, HEIGHT = 120, 250
Points = tuple[tuple[float, float], ...]

# (muscle or None for the plain figure, points of the left half)
_FRONT: list[tuple[str | None, Points]] = [
    (None, ((60, 4), (70, 8), (72, 22), (66, 32), (60, 33))),  # head
    (None, ((60, 33), (66, 32), (67, 39), (60, 40))),  # neck
    ("chest", ((60, 42), (82, 41), (85, 57), (77, 67), (60, 68))),
    ("front_delts", ((83, 39), (92, 41), (95, 52), (88, 59), (85, 55))),
    ("side_delts", ((92, 41), (98, 45), (99, 57), (95, 52))),
    ("biceps", ((88, 61), (97, 57), (101, 82), (93, 87), (88, 73))),
    ("forearms", ((93, 89), (101, 84), (106, 116), (99, 119))),
    (None, ((99, 121), (106, 118), (109, 130), (102, 132))),  # hand
    ("abs", ((60, 70), (74, 70), (75, 108), (60, 112))),
    (None, ((76, 69), (85, 60), (83, 100), (76, 108))),  # side of the waist
    (None, ((60, 113), (76, 109), (80, 118), (61, 122))),  # hip
    ("quads", ((62, 124), (81, 119), (83, 150), (79, 178), (67, 178), (62, 150))),
    (None, ((67, 180), (79, 180), (78, 188), (67, 188))),  # knee
    (None, ((67, 190), (78, 190), (77, 234), (69, 234))),  # shin
    (None, ((69, 236), (77, 236), (81, 244), (68, 244))),  # foot
]
_BACK: list[tuple[str | None, Points]] = [
    (None, ((60, 4), (70, 8), (72, 22), (66, 32), (60, 33))),
    ("upper_back", ((60, 33), (67, 35), (83, 40), (79, 58), (60, 65))),
    ("rear_delts", ((83, 39), (92, 41), (95, 52), (88, 59), (81, 56))),
    ("side_delts", ((92, 41), (98, 45), (99, 57), (95, 52))),
    ("lats", ((60, 67), (79, 60), (86, 62), (82, 97), (72, 90), (60, 90))),
    ("lower_back", ((60, 92), (72, 92), (76, 109), (60, 112))),
    ("triceps", ((88, 61), (97, 57), (101, 82), (93, 87), (88, 73))),
    ("forearms", ((93, 89), (101, 84), (106, 116), (99, 119))),
    (None, ((99, 121), (106, 118), (109, 130), (102, 132))),
    ("glutes", ((60, 113), (77, 110), (82, 124), (77, 137), (60, 137))),
    ("hamstrings", ((62, 139), (79, 138), (82, 160), (78, 180), (67, 180), (62, 160))),
    (None, ((67, 182), (78, 182), (78, 188), (67, 188))),
    ("calves", ((67, 190), (79, 190), (80, 210), (75, 234), (70, 234), (66, 210))),
    (None, ((69, 236), (77, 236), (81, 244), (68, 244))),
]
VIEWS = {"front": _FRONT, "back": _BACK}


@dataclass(frozen=True)
class Area:
    points: str  # an SVG polygon's points
    muscle: str | None
    level: int  # 0 ready .. 4; 0 for the plain figure
    title: str


def _svg_points(points: Points) -> str:
    return " ".join(f"{x:g},{y:g}" for x, y in points)


def _mirrored(points: Points) -> Points:
    return tuple((WIDTH - x, y) for x, y in reversed(points))


def figure(view: str, levels: dict[str, int], titles: dict[str, str]) -> list[Area]:
    """The areas of one view, both halves, shaded by `levels` and titled by `titles` (keyed by muscle)."""
    areas = []
    for muscle, half in VIEWS[view]:
        for points in (half, _mirrored(half)):
            if muscle is None:
                areas.append(Area(_svg_points(points), None, 0, ""))
            else:
                areas.append(Area(_svg_points(points), muscle, levels.get(muscle, 0), titles.get(muscle, "")))
    return areas
