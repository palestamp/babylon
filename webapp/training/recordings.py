"""Voice notes from a phone, kept in the database only until they are text."""

from typing import Any

from django import forms

MAX_MB = 10  # minutes of speech, even uncompressed (the provider takes 25)


def audio_kind(data: bytes) -> str | None:
    """The file extension of a recording in a format the provider reads, by its first bytes: a phone may call it
    anything."""
    if data[4:8] == b"ftyp":
        return "m4a"  # what an iPhone records
    if data[:4] == b"RIFF" and data[8:12] == b"WAVE":
        return "wav"
    if data[:3] == b"ID3" or (len(data) > 1 and data[0] == 0xFF and data[1] & 0xE0 == 0xE0 and data[1] & 0x06):
        return "mp3"
    return {b"OggS": "ogg", b"fLaC": "flac", b"\x1a\x45\xdf\xa3": "webm"}.get(data[:4])


class RecordingField(forms.FileField):
    """An optional recording; its cleaned value is its bytes, empty without one."""

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(required=False, **kwargs)

    def clean(self, data: Any, initial: Any = None) -> bytes:
        upload = super().clean(data, initial)
        if not upload:
            return b""
        if upload.size is None or upload.size > MAX_MB * 1024 * 1024:
            raise forms.ValidationError(f"Limit recordings to {MAX_MB} MB.")
        recording: bytes = upload.read()
        if audio_kind(recording) is None:
            raise forms.ValidationError("Use an M4A, MP3, WAV, FLAC, OGG or WebM recording.")
        return recording
