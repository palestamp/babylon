"""Fetching a dictionary's sources into `LEXICON_SOURCES_DIR`, a folder they share. A file already there is kept unless
a refresh is asked for; a download goes to `<name>.part` first, so a broken one never passes for a whole file.

kaikki.org marks its per-language files as deprecated: if the English Wiktionary's Dutch file goes, its successor is
the full raw dump (`raw-wiktextract-data.jsonl.gz`, 3 GB) filtered on `lang_code` "nl"."""

import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import ClassVar

from webapp import http_client

KAIKKI = "https://kaikki.org/dictionary"
RUSSIAN_WIKTIONARY = f"{KAIKKI}/downloads/ru/ru-extract.jsonl.gz"
WIKDICT = "https://download.wikdict.com/dictionaries/sqlite/"
TIMEOUT = (10, 120)  # (connect, read between chunks) seconds
CHUNK = 1 << 20


@dataclass(frozen=True)
class Sources:
    """Where each downloaded file is; a dictionary's importer names its own (`files`, `wikdict_pairs`)."""

    folder: Path
    wikdict_pairs: ClassVar[tuple[str, ...]] = ()

    @property
    def russian(self) -> Path:
        """The Russian Wiktionary, which every dictionary reads."""
        return self.folder / "wiktionary-ru.jsonl.gz"

    def wikdict(self, pair: str) -> Path:
        return self.folder / f"wikdict-{pair}.sqlite3"

    def files(self) -> list[tuple[str, Path]]:
        """(URL, target) of every download but WikDict's."""
        raise NotImplementedError

    def missing(self) -> list[Path]:
        paths = [path for _, path in self.files()] + [self.wikdict(pair) for pair in self.wikdict_pairs]
        return [path for path in paths if not path.exists()]


def latest_wikdict() -> str:
    """The URL of WikDict's newest release folder (`2_2026-11/`)."""
    listing = http_client.get(WIKDICT, timeout=TIMEOUT).text
    releases: list[str] = sorted(set(re.findall(r'href="(2_\d{4}-\d{2}[a-z]?/)"', listing)))
    if not releases:
        raise RuntimeError(f"no WikDict release found at {WIKDICT}")
    return WIKDICT + releases[-1]


def fetch(url: str, target: Path) -> None:
    partial = target.with_name(target.name + ".part")
    response = http_client.get(url, timeout=TIMEOUT, stream=True)
    with partial.open("wb") as f:
        for chunk in response.iter_content(CHUNK):
            f.write(chunk)
    partial.replace(target)


def download(sources: Sources, *, refresh: bool, say: Callable[[str], None]) -> None:
    sources.folder.mkdir(parents=True, exist_ok=True)
    wanted = sources.files()
    if refresh or any(not sources.wikdict(pair).exists() for pair in sources.wikdict_pairs):
        release = latest_wikdict()
        wanted += [(f"{release}{pair}.sqlite3", sources.wikdict(pair)) for pair in sources.wikdict_pairs]
    for url, target in wanted:
        if target.exists() and not refresh:
            continue
        say(f"downloading {url}")
        fetch(url, target)
