"""Fetching and validating images from untrusted sources.

`fetch_image` is the only way to download a user- or third-party-supplied image
URL: http(s) only, public addresses only (checked on every redirect hop), a hard
byte cap, and a Pillow check under a pixel limit. `prepare_scan_photo` does the
Pillow check and downscaling for uploaded photos.

The host check resolves the name before connecting, so a DNS rebinding attacker
with a very short TTL could still get through; closing that needs a pinned
connection and is out of scope here.
"""

import io
import ipaddress
import logging
import socket
from urllib.parse import urljoin, urlsplit

from PIL import Image

from webapp import http_client

logger = logging.getLogger(__name__)

MAX_IMAGE_BYTES = 10 * 1024 * 1024
MAX_IMAGE_PIXELS = 50_000_000
MAX_REDIRECTS = 3
SCAN_PHOTO_MAX_SIDE = 2000

# Pillow warns at this many pixels and raises at twice as many.
Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS


class ImageRejected(ValueError):
    """The URL or the bytes are not an acceptable image."""


def _check_public_host(url: str) -> None:
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ImageRejected(f"unsupported URL: {url!r}")
    try:
        infos = socket.getaddrinfo(parts.hostname, parts.port or 443)
    except socket.gaierror as e:
        raise ImageRejected(f"cannot resolve {parts.hostname!r}") from e
    for info in infos:
        address = ipaddress.ip_address(info[4][0])
        if not address.is_global:
            raise ImageRejected(f"{parts.hostname!r} resolves to a non-public address")


def _verify(blob: bytes) -> Image.Image:
    """Open the bytes with Pillow, rejecting non-images and oversized pictures."""
    try:
        with Image.open(io.BytesIO(blob)) as probe:
            probe.verify()
        image = Image.open(io.BytesIO(blob))
    except (OSError, Image.DecompressionBombError, SyntaxError) as e:
        raise ImageRejected("not a readable image") from e
    width, height = image.size
    if width * height > MAX_IMAGE_PIXELS:
        raise ImageRejected(f"image is too large ({width}x{height})")
    return image


def fetch_image(url: str, *, max_bytes: int = MAX_IMAGE_BYTES) -> bytes:
    """Download an image, raising `ImageRejected` (or `requests.RequestException`)."""
    for _ in range(MAX_REDIRECTS + 1):
        _check_public_host(url)
        response = http_client.get(url, stream=True, allow_redirects=False)
        with response:
            if response.is_redirect:
                location = response.headers.get("Location")
                if not location:
                    raise ImageRejected("redirect without a location")
                url = urljoin(url, location)
                continue
            content_type = response.headers.get("Content-Type", "")
            if not content_type.lower().startswith("image/"):
                raise ImageRejected(f"not an image: {content_type or 'no content type'}")
            declared = response.headers.get("Content-Length", "")
            if declared.isdigit() and int(declared) > max_bytes:
                raise ImageRejected(f"image is larger than {max_bytes} bytes")
            chunks: list[bytes] = []
            size = 0
            for chunk in response.iter_content(64 * 1024):
                size += len(chunk)
                if size > max_bytes:
                    raise ImageRejected(f"image is larger than {max_bytes} bytes")
                chunks.append(chunk)
        blob = b"".join(chunks)
        _verify(blob).close()
        return blob
    raise ImageRejected("too many redirects")


def prepare_scan_photo(blob: bytes) -> tuple[bytes, str]:
    """Validate an uploaded photo and return it as a downscaled JPEG with its MIME type."""
    image = _verify(blob)
    try:
        image.thumbnail((SCAN_PHOTO_MAX_SIDE, SCAN_PHOTO_MAX_SIDE))
        out = io.BytesIO()
        image.convert("RGB").save(out, "JPEG", quality=85)
    except (OSError, Image.DecompressionBombError) as e:
        raise ImageRejected("not a readable image") from e
    finally:
        image.close()
    return out.getvalue(), "image/jpeg"
