"""Photos people upload (of meals, of themselves), kept in the database as small JPEGs without metadata."""

from io import BytesIO
from typing import Any

from django import forms
from django.core.files.uploadedfile import UploadedFile
from PIL import Image, ImageOps
from pillow_heif import register_heif_opener

register_heif_opener()  # an iPhone's own format: Pillow opens it as "HEIF"

MAX_MB = 25
MAX_PIXELS = 50_000_000  # an iPhone takes 24 MP by default and 48 MP at most


def small_jpeg(upload: UploadedFile[bytes]) -> bytes:
    """At most 1024 px a side, upright. Raises `ValidationError` for what is no photo or too large a one."""
    if upload.size is None or upload.size > MAX_MB * 1024 * 1024:
        raise forms.ValidationError(f"Limit photos to {MAX_MB} MB.")
    try:
        with Image.open(upload, formats=["JPEG", "PNG", "HEIF"]) as source:
            if source.width * source.height > MAX_PIXELS:
                raise forms.ValidationError(f"Resize the photo to {MAX_PIXELS // 1_000_000} MP or less.")
            source.thumbnail((1024, 1024))
            image = ImageOps.exif_transpose(source).convert("RGB")
            image.info.clear()
            out = BytesIO()
            image.save(out, format="JPEG", quality=82)
            return out.getvalue()
    except (Image.DecompressionBombError, OSError, ValueError, SyntaxError, RuntimeError) as exc:
        raise forms.ValidationError("Use a JPEG, PNG or HEIC photo.") from exc


class PhotoField(forms.FileField):
    """An optional photo; its cleaned value is the small JPEG, empty without one."""

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(required=False, **kwargs)

    def clean(self, data: Any, initial: Any = None) -> bytes:
        upload = super().clean(data, initial)
        return small_jpeg(upload) if upload else b""
