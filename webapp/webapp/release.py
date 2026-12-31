"""Which release runs here, and since when. The version is the one in pyproject.toml, which the release workflow bumps.
The Docker entrypoint runs `python -m webapp.release` at every start: it notes a version that wasn't running before, so
that a restart keeps the time of the deployment."""

import json
import os
import tomllib
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import cache
from pathlib import Path

from django.conf import settings
from django.utils import timezone
from django.utils.timesince import timesince


@dataclass(frozen=True)
class Release:
    version: str
    deployed_at: datetime | None = None  # unknown in development, where nothing is deployed

    @property
    def deployed_ago(self) -> str:
        """In the largest unit only: "2 days ago"."""
        if self.deployed_at is None:
            return ""
        now = timezone.now()
        if (now - self.deployed_at).total_seconds() < 60:
            return "just now"
        return f"{timesince(self.deployed_at, now, depth=1)} ago"


@cache
def running_version() -> str:
    """Read once: a new version is a new process. Empty if there is no pyproject.toml."""
    base = Path(settings.BASE_DIR)
    for folder in (base, base.parent):  # beside manage.py in the image, one up in the repository
        try:
            return str(tomllib.loads((folder / "pyproject.toml").read_text())["project"]["version"])
        except FileNotFoundError:
            continue
    return ""


def note_path() -> Path:
    return Path(settings.DATABASE_PATH).with_name("release.json")


def _noted() -> Release | None:
    """What the last start with a new version wrote; None if that is missing or unreadable."""
    try:
        note = json.loads(note_path().read_text())
        return Release(str(note["version"]), datetime.fromisoformat(note["deployed_at"]).astimezone(UTC))
    except OSError, ValueError, KeyError, TypeError:
        return None


def current_release() -> Release | None:
    version = running_version()
    if not version:
        return None
    noted = _noted()
    return noted if noted and noted.version == version else Release(version)


def note_release() -> None:
    """Remember that the running version was deployed now, unless it already ran here before this start."""
    version = running_version()
    noted = _noted()
    if not version or (noted and noted.version == version):
        return
    path = note_path()
    draft = path.with_suffix(".tmp")
    draft.write_text(json.dumps({"version": version, "deployed_at": timezone.now().isoformat()}))
    draft.replace(path)  # whole or not at all


if __name__ == "__main__":
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "webapp.settings")
    note_release()
