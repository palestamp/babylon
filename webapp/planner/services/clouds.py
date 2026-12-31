"""The noise map that lies over a week: where it is dark, the events of the week page have their grain (`planner.css`).

Perlin noise from a seed, the year and the number of the week, so every week has clouds of its own and keeps them. Their
size and their depth are picked in the settings (`config.LOOKS`), a step from 1 to `SIZES` and to `len(DEPTHS)`.
"""

from functools import lru_cache
from io import BytesIO

import numpy as np
from numpy.typing import NDArray
from PIL import Image

type Grid = NDArray[np.float64]

HEIGHT, WIDTH = 360, 420  # stretched over the seven days, it is smooth enough for that
CELLS = ((16, 20), (11, 14), (7, 9), (4, 5), (3, 4), (2, 3))  # by size: down and across, the larger the fewer
OCTAVES = ((1, 1.0), (2, 0.5), (4, 0.22))  # times as many cells, share
# by depth: the share of the map that is at its clearest, where it would be at its densest, and the opacity of both
DEPTHS = (
    (0.0, 1.0, 0.15, 0.55),
    (0.1, 1.0, 0.1, 0.6),
    (0.25, 1.0, 0.05, 0.66),
    (0.4, 1.05, 0.0, 0.73),
    (0.44, 0.95, 0.0, 0.8),
    (0.48, 0.85, 0.0, 0.86),
    (0.5, 0.72, 0.0, 0.92),
)
SIZES = len(CELLS)


def _smooth(t: Grid) -> Grid:
    return t * t * t * (t * (6 * t - 15) + 10)


def _perlin(random: np.random.Generator, down: int, across: int) -> Grid:
    """One octave; its edges meet, as the maps of the grain's hues are shifted a little."""
    angles = random.uniform(0, 2 * np.pi, (down, across))
    y, x = np.meshgrid(np.arange(HEIGHT) * down / HEIGHT, np.arange(WIDTH) * across / WIDTH, indexing="ij")
    row, column = y.astype(int), x.astype(int)
    dy, dx = y - row, x - column

    def corner(below: int, right: int) -> Grid:
        angle = angles[(row + below) % down, (column + right) % across]
        slope: Grid = np.cos(angle) * (dx - right) + np.sin(angle) * (dy - below)
        return slope

    u, v = _smooth(dx), _smooth(dy)
    top, bottom = corner(0, 0) * (1 - u) + corner(0, 1) * u, corner(1, 0) * (1 - u) + corner(1, 1) * u
    return top * (1 - v) + bottom * v


@lru_cache(maxsize=32)
def clouds(year: int, week: int, size: int, depth: int) -> bytes:
    """The map of an ISO week as a WebP whose opacity is how dense the grain is."""
    random = np.random.default_rng((year, week))
    down, across = CELLS[size - 1]
    light, dark, clearest, densest = DEPTHS[depth - 1]
    octaves = (share * _perlin(random, down * times, across * times) for times, share in OCTAVES)
    noise = sum(octaves, np.zeros((HEIGHT, WIDTH)))
    ranks = noise.ravel().argsort().argsort().reshape(noise.shape) / noise.size  # as much light and dark in every week
    dense = np.clip((ranks - light) / (dark - light), 0, 1)
    dense = dense * dense * (3 - 2 * dense)
    pixels = np.zeros((HEIGHT, WIDTH, 4), np.uint8)
    pixels[..., 3] = ((clearest + (densest - clearest) * dense) * 255).round()
    file = BytesIO()
    Image.fromarray(pixels).save(file, "WEBP", lossless=True, exact=True)
    return file.getvalue()
