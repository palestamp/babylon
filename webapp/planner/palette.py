"""Press colours, in picker order. A swatch has its own week fill and a solid edge for marks on paper."""

from collections import Counter
from collections.abc import Iterable
from typing import NamedTuple


class Swatch(NamedTuple):
    color: str
    fill: str
    edge: str
    previous: str  # the preset it replaces, also found in old undo snapshots


PRESS = {
    #                  series     fill       edge       previous
    "Klein": Swatch("#1934ee", "#b3c5ff", "#1934ee", "#0666c0"),
    "Vermilion": Swatch("#f33518", "#ffb0a4", "#f33117", "#dc4f55"),
    "Acid": Swatch("#bcdb14", "#eefd95", "#747b04", "#669600"),
    "Ink": Swatch("#122347", "#b9c8da", "#142446", "#4a38b0"),
    "Punch": Swatch("#f01786", "#ffb5e0", "#f01786", "#d95aae"),
    "Putty": Swatch("#897e6b", "#e5dfcd", "#897e6b", "#8c8981"),
    "Jade": Swatch("#019469", "#98e3c0", "#0e9060", "#00a071"),
    "Violet": Swatch("#812aff", "#d7b3fe", "#812aff", "#7f47c0"),
    "Azure": Swatch("#00a5ef", "#9be5ff", "#0092db", "#458bdd"),
    "Oxblood": Swatch("#791839", "#e6a9b6", "#77183a", "#b3134c"),
    "Safety": Swatch("#ff7400", "#ffca88", "#de6a0a", "#db6826"),
    "Spruce": Swatch("#075747", "#a9cfbf", "#075747", "#0a7030"),
    "Steel": Swatch("#526686", "#dde5f7", "#526686", "#00777d"),
    "Lemon": Swatch("#ffcd11", "#ffea81", "#b18305", "#b08500"),
    "Plum": Swatch("#522056", "#d0b3d4", "#522056", "#aa3488"),
    "Brass": Swatch("#99620c", "#dec79e", "#9b610c", "#a35c00"),
    "Reef": Swatch("#00cabe", "#8bf5e6", "#0f9aa1", "#009aae"),
    "Phlox": Swatch("#c825d5", "#f8c5ff", "#c825d5", "#9674dc"),
    "Moss": Swatch("#659b13", "#c9e498", "#5b9b0d", "#66700a"),
    "Graphite": Swatch("#353635", "#d3d0cd", "#353635", "#4a4d52"),
}
PRESETS = [(s.color, name) for name, s in PRESS.items()]
DEFAULT = PRESS["Putty"].color
OFFERED = [s.color for name, s in PRESS.items() if name not in ("Putty", "Graphite")]
BY_COLOR = {value: s for s in PRESS.values() for value in (s.color, s.previous)}


def current(color: str) -> str:
    """Keep custom colours as they were, even when the form is saved."""
    swatch = BY_COLOR.get(color.lower())
    return swatch.color if swatch else color


def least_used(colors: Iterable[str]) -> str:
    used = Counter(current(color) for color in colors)
    return min(OFFERED, key=lambda color: used[color])
