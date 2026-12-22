"""Write what Claude works from: `<OUT>/task.md`, with the issue, the owner's comments and the pictures in them.

The repository is public and anyone may comment, so only text the owner wrote goes in (and our own first comment,
which the owner may be answering). Reads `REPO`, `OWNER`, `ISSUE`, `PR` (empty without one), `OUT` and `GH_TOKEN`.
"""

import json
import os
import re
import subprocess
import urllib.request
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .marks import ACTIONS_BOT, REPORT_MARKER, TRIAGE_MARKER

# pictures are only ever fetched from GitHub's own attachment links
IMAGE_URL = re.compile(r"https://github\.com/user-attachments/assets/[0-9a-fA-F-]{36}")
MAX_IMAGE_BYTES = 10 * 1024 * 1024
MAX_IMAGES = 10

Api = Callable[[str, bool], Any]
Fetch = Callable[[str], bytes]


@dataclass(frozen=True)
class Note:
    """One comment or review."""

    author: str
    at: str  # ISO 8601, so it sorts
    body: str
    where: str


def gh_api(path: str, paginate: bool) -> Any:
    args = ["gh", "api", path, *(["--paginate", "--slurp"] if paginate else [])]
    data = json.loads(subprocess.run(args, check=True, capture_output=True, text=True).stdout)
    return [item for page in data for item in page] if paginate else data


def fetch_url(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "babylon-claude-loop"})
    with urllib.request.urlopen(request, timeout=30) as response:
        return bytes(response.read(MAX_IMAGE_BYTES + 1))


def trusted(author: str, body: str, owner: str) -> bool:
    """The owner's own words, or what our workflows said (only they can post as the actions bot)."""
    return author == owner or (author == ACTIONS_BOT and (TRIAGE_MARKER in body or REPORT_MARKER in body))


def collect_notes(api: Api, repo: str, owner: str, issue: int, pr: int | None) -> list[Note]:
    """The trusted comments on the issue and on its pull request (conversation, reviews, line comments), oldest first."""
    found = [(item, "on the issue") for item in api(f"repos/{repo}/issues/{issue}/comments", True)]
    if pr:
        found += [(item, "on the pull request") for item in api(f"repos/{repo}/issues/{pr}/comments", True)]
        found += [(item, "in a review of the pull request") for item in api(f"repos/{repo}/pulls/{pr}/reviews", True)]
        found += [
            (item, f"on {item['path']} line {item.get('line') or item.get('original_line')}")
            for item in api(f"repos/{repo}/pulls/{pr}/comments", True)
        ]
    notes = [
        Note(
            author=item["user"]["login"],
            at=item.get("created_at") or item.get("submitted_at") or "",
            body=item["body"],
            where=where,
        )
        for item, where in found
        if item.get("body") and trusted(item["user"]["login"], item["body"], owner)
    ]
    return sorted(notes, key=lambda note: note.at)


def image_suffix(data: bytes) -> str | None:
    """The extension for the picture these bytes are; None for anything else."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if data.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return ".gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    return None


def save_images(texts: Sequence[str], folder: Path, fetch: Fetch) -> list[tuple[str, str]]:
    """(file, link) for each attached picture in `texts`; one that can't be read is left out."""
    urls = list(dict.fromkeys(url for text in texts for url in IMAGE_URL.findall(text)))
    saved: list[tuple[str, str]] = []
    for url in urls[:MAX_IMAGES]:
        try:
            data = fetch(url)
        except (OSError, ValueError) as error:
            print(f"could not download {url}: {error}")
            continue
        suffix = image_suffix(data)
        if suffix is None or len(data) > MAX_IMAGE_BYTES:
            continue  # a video, say
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / f"{len(saved) + 1}{suffix}"
        target.write_bytes(data)
        saved.append((target.name, url))
    return saved


def render(number: int, title: str, body: str, notes: Sequence[Note], images: Sequence[tuple[str, str]]) -> str:
    parts = [f"# Issue #{number}: {title}", body.strip() or "(no description)"]
    if notes:
        parts.append("## Comments, oldest first (the newest one from the owner wins)")
    for note in notes:
        if REPORT_MARKER in note.body:
            who = "Report of an earlier run"
        elif note.author == ACTIONS_BOT:
            who = "Claude's first comment"
        else:
            who = "The owner"
        parts.append(f"### {who}, {note.at}, {note.where}\n\n{note.body.strip()}")
    if images:
        parts.append("## Pictures attached above (open them with the Read tool)")
        parts.append("\n".join(f"- .claude-run/images/{name}: {url}" for name, url in images))
    return "\n\n".join(parts) + "\n"


def write_task(
    api: Api, fetch: Fetch, repo: str, owner: str, issue: int, pr: int | None, out: Path
) -> Path:  # the file written
    data = api(f"repos/{repo}/issues/{issue}", False)
    if data["user"]["login"] != owner:
        raise SystemExit(f"#{issue} was not opened by {owner}: Claude only works on the owner's issues")
    notes = collect_notes(api, repo, owner, issue, pr)
    body = data.get("body") or ""
    images = save_images([body, *(note.body for note in notes)], out / "images", fetch)
    out.mkdir(parents=True, exist_ok=True)
    task = out / "task.md"
    task.write_text(render(issue, data["title"], body, notes, images))
    return task


def main() -> None:
    write_task(
        gh_api,
        fetch_url,
        repo=os.environ["REPO"],
        owner=os.environ["OWNER"],
        issue=int(os.environ["ISSUE"]),
        pr=int(os.environ.get("PR") or 0) or None,
        out=Path(os.environ["OUT"]),
    )


if __name__ == "__main__":
    main()
