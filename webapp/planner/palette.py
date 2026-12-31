"""The colours a series or a label can have.

Clear but not glaring on the paper, made in OKLCH (where equal numbers look equal): two rows, each of about
one lightness, with the hues of one between those of the other. Even lightness is what makes the faint uses of a colour
work (`planner.css` mixes it with the paper: a block 22%, a late one 18%, a label 5%, its handle 28%, a project's
line in the year 45%), and it keeps the solid bar, like the year's ticks, readable on the paper and on any label.
`tests/test_palette.py` holds these and that they can be told apart, also from the accent, which means "late".
"""

from collections import Counter
from collections.abc import Iterable

DEEP = [
    ("#b3134c", "Crimson"),
    ("#a35c00", "Copper"),
    ("#66700a", "Olive"),
    ("#0a7030", "Green"),
    ("#00777d", "Teal"),
    ("#0666c0", "Blue"),
    ("#4a38b0", "Indigo"),
    ("#7f47c0", "Purple"),
    ("#aa3488", "Berry"),
    ("#4a4d52", "Graphite"),
]
LIGHT = [
    ("#dc4f55", "Coral"),
    ("#db6826", "Orange"),
    ("#b08500", "Amber"),
    ("#669600", "Lime"),
    ("#00a071", "Emerald"),
    ("#009aae", "Aqua"),
    ("#458bdd", "Sky"),
    ("#9674dc", "Lavender"),
    ("#d95aae", "Pink"),
    ("#8c8981", "Stone"),
]
PRESETS = DEEP + LIGHT  # as shown, ten to a row
DEFAULT = "#8c8981"  # what nobody chose a colour for, like Google's events: quiet

# A new one is offered the first of these used least: neighbours are far apart, and the greys are left to be chosen.
ORDER = (
    "Blue Orange Green Pink Indigo Amber Teal Coral Purple Lime Copper Sky Berry Emerald Olive Lavender Crimson Aqua"
)
OFFERED = [{name: color for color, name in PRESETS}[name] for name in ORDER.split()]


def least_used(colors: Iterable[str]) -> str:
    used = Counter(color.lower() for color in colors)
    return min(OFFERED, key=lambda color: used[color])
