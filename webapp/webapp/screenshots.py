"""Screenshots sent with feedback: cleaned here, then uploaded to GitHub as attachments an issue can show.

The upload is the one `gh issue create --attach` makes (`internal/attachments` in cli/cli); GitHub's REST reference does
not describe it. An upload can't be undone, so everything is checked before the first one.
"""

from dataclasses import dataclass
from io import BytesIO

from django.core.files.uploadedfile import UploadedFile
from PIL import Image, ImageOps
from pillow_heif import register_heif_opener

from webapp import http_client

register_heif_opener()  # an iPhone's photos: Pillow opens them as "HEIF"

MOST = 4  # in one message
MAX_UPLOAD_MB = 25
MAX_PIXELS = 50_000_000
MAX_BYTES = 10 * 1024 * 1024  # GitHub's limit for a picture
FORMATS = ("PNG", "JPEG", "WEBP", "HEIF")


class BadScreenshot(Exception):
    """What was attached can't be sent; the text is for the person."""


@dataclass(frozen=True)
class Screenshot:
    data: bytes
    extension: str
    content_type: str


def _encode(image: Image.Image, format: str) -> bytes:
    out = BytesIO()
    if format == "PNG":
        image.save(out, format="PNG")
    else:
        image.convert("RGB").save(out, format="JPEG", quality=90)
    return out.getvalue()


def clean(upload: UploadedFile[bytes]) -> Screenshot:
    """The picture drawn again, upright and without its metadata: a phone's photo says where it was taken, and the
    issue may be public. A PNG stays one (sharp text) unless it is too large for GitHub."""
    if upload.size is None or upload.size > MAX_UPLOAD_MB * 1024 * 1024:
        raise BadScreenshot(f"a screenshot can be at most {MAX_UPLOAD_MB} MB")
    try:
        with Image.open(upload, formats=FORMATS) as source:
            if source.width * source.height > MAX_PIXELS:
                raise BadScreenshot(f"a screenshot can be at most {MAX_PIXELS // 1_000_000} megapixels")
            png = source.format == "PNG"
            upright = ImageOps.exif_transpose(source)
            image = upright.convert("RGBA" if upright.has_transparency_data else "RGB")
            image.info.clear()
            if png and len(data := _encode(image, "PNG")) <= MAX_BYTES:
                return Screenshot(data, "png", "image/png")
            data = _encode(image, "JPEG")
    except (Image.DecompressionBombError, OSError, ValueError, SyntaxError, RuntimeError) as error:
        raise BadScreenshot("a screenshot has to be a PNG, JPEG, WebP or HEIC picture") from error
    if len(data) > MAX_BYTES:
        raise BadScreenshot("a screenshot is too large for GitHub")
    return Screenshot(data, "jpg", "image/jpeg")


def clean_all(uploads: list[UploadedFile[bytes]]) -> list[Screenshot]:
    if len(uploads) > MOST:
        raise BadScreenshot(f"at most {MOST} screenshots fit in one message")
    return [clean(upload) for upload in uploads]


def upload_all(screenshots: list[Screenshot], repo: str, headers: dict[str, str]) -> list[str]:
    """Upload them for the issues of `repo`; returns their URLs. Raises `requests.RequestException`, or `ValueError`,
    `KeyError` or `TypeError` for an answer that isn't the expected one."""
    if not screenshots:
        return []
    repository = int(http_client.get(f"https://api.github.com/repos/{repo}", headers=headers).json()["id"])
    urls = []
    for number, screenshot in enumerate(screenshots, start=1):
        response = http_client.post_bytes(
            "https://uploads.github.com/user-attachments/assets",
            data=screenshot.data,
            params={
                "name": f"screenshot-{number}.{screenshot.extension}",
                "content_type": screenshot.content_type,
                "repository_id": str(repository),
            },
            headers=headers,
        )
        url = str(response.json()["url"])
        if not url.startswith("https://github.com/"):
            raise ValueError("the upload's answer has no GitHub address")
        urls.append(url)
    return urls
