from PIL import Image
import collections


def get_most_frequent_border_color(
    im: Image,
    band_width_percent=0.07,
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

    counter = collections.Counter()
    border_bands = [im.crop(box) for box in boxes]
    for band in border_bands:
        colors = {v: k for k, v in band.getcolors(2_000_000)}
        counter.update(colors)

    most_common_border_color = counter.most_common(1)[0][0]
    print(im.mode)
    # for box in boxes:
    #     mono_color_band_im = Image.new(
    #         im.mode,
    #         size=(box[2] - box[0], box[3] - box[1]),
    #         color=most_common_border_color,
    #     )

    #     im.paste(mono_color_band_im, box)

    return most_common_border_color


def clamp(x):
    return max(0, min(x, 255))


def rgb_to_hex(r, g, b):
    return "{0:02x}{1:02x}{2:02x}".format(clamp(r), clamp(g), clamp(b))
