"""Photos people upload (of meals, of themselves), kept in the database as small JPEGs without metadata."""

from io import BytesIO
from typing import Any

from django import forms
from django.core.files.uploadedfile import UploadedFile
from django.utils.datastructures import MultiValueDict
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


class ManyFilesInput(forms.FileInput):
    allow_multiple_selected = True

    def value_from_datadict(self, data: Any, files: MultiValueDict[str, Any], name: str) -> list[Any]:
        return files.getlist(name) if isinstance(files, MultiValueDict) else []


class PhotosField(forms.Field):
    """Up to `most` photos chosen at once; its cleaned value is their small JPEGs, in the order chosen."""

    widget = ManyFilesInput

    def __init__(self, *, most: int, **kwargs: Any) -> None:
        super().__init__(required=False, **kwargs)
        self.most = most

    def clean(self, value: list[UploadedFile[bytes]]) -> list[bytes]:
        if len(value) > self.most:
            raise forms.ValidationError(f"Choose at most {self.most} photos.")
        return [small_jpeg(upload) for upload in value]
