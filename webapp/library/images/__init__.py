from PIL.Image import Image
import collections
import typing as t


def get_most_frequent_border_color(
    im: Image,
    band_width_percent: float = 0.07,
) -> tuple[int, int, int]:
    im = im.convert("RGB")
    width = im.size[0]
    height = im.size[1]
    band_width = int(min(width, height) * band_width_percent)

    boxes = [
        (0, 0, band_width, height),
        (width - band_width, 0, width, height),
        (band_width, 0, width - band_width, band_width),
        (band_width, height - band_width, width - band_width, height),
    ]

    counter = collections.Counter[tuple[int, int, int]]()
    border_bands = [im.crop(box) for box in boxes]
    for band in border_bands:
        colors: dict[t.Any, int] = {v: k for k, v in band.getcolors(2_000_000) or []}
        counter.update(colors)

    most_common_border_color = counter.most_common(1)[0][0]
    return most_common_border_color


def clamp(x: int) -> int:
    return max(0, min(x, 255))


def rgb_to_hex(r: int, g: int, b: int) -> str:
    return "{0:02x}{1:02x}{2:02x}".format(clamp(r), clamp(g), clamp(b))
