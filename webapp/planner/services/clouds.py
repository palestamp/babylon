"""The noise map that lies over a week: where it is dark, the events of the week page have their grain (`planner.css`).

Perlin noise from a seed, the year and the number of the week, so every week has clouds of its own and keeps them.
"""

from functools import lru_cache
from io import BytesIO

import numpy as np
from numpy.typing import NDArray
from PIL import Image

type Grid = NDArray[np.float64]

HEIGHT, WIDTH = 360, 420  # stretched over the seven days, it is smooth enough for that
OCTAVES = ((4, 5, 1.0), (8, 10, 0.5), (16, 20, 0.22))  # cells down, cells across, share
LIGHT, DARK = 0.4, 1.05  # the share of the map without any grain, and where the grain would be at its densest
DENSEST = 0.73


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


@lru_cache(maxsize=16)
def clouds(year: int, week: int) -> bytes:
    """The map of an ISO week as a WebP whose opacity is how dense the grain is."""
    random = np.random.default_rng((year, week))
    noise = sum((share * _perlin(random, down, across) for down, across, share in OCTAVES), np.zeros((HEIGHT, WIDTH)))
    ranks = noise.ravel().argsort().argsort().reshape(noise.shape) / noise.size  # as much light and dark in every week
    dark = np.clip((ranks - LIGHT) / (DARK - LIGHT), 0, 1)
    pixels = np.zeros((HEIGHT, WIDTH, 4), np.uint8)
    pixels[..., 3] = (dark * dark * (3 - 2 * dark) * DENSEST * 255).round()
    file = BytesIO()
    Image.fromarray(pixels).save(file, "WEBP", lossless=True, exact=True)
    return file.getvalue()
