"""Fetching the sources into `DICTIONARY_SOURCES_DIR` (about 500 MB). A file already there is kept unless a refresh
is asked for; a download goes to `<name>.part` first, so a broken one never passes for a whole file.

kaikki.org marks its per-language files as deprecated: if the English Wiktionary's Dutch file goes, its successor is
the full raw dump (`raw-wiktextract-data.jsonl.gz`, 3 GB) filtered on `lang_code` "nl"."""

import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from webapp import http_client

KAIKKI = "https://kaikki.org/dictionary"
WIKDICT = "https://download.wikdict.com/dictionaries/sqlite/"
FREQUENCY = "https://raw.githubusercontent.com/hermitdave/FrequencyWords/master/content/2018/nl/nl_50k.txt"
WIKDICT_PAIRS = ("nl-en", "nl-ru", "en-nl", "ru-nl")
TIMEOUT = (10, 120)  # (connect, read between chunks) seconds
CHUNK = 1 << 20


@dataclass(frozen=True)
class Sources:
    """Where each downloaded file is."""

    folder: Path

    @property
    def english(self) -> Path:
        return self.folder / "wiktionary-en-dutch.jsonl.gz"

    @property
    def dutch(self) -> Path:
        return self.folder / "wiktionary-nl.jsonl.gz"

    @property
    def russian(self) -> Path:
        return self.folder / "wiktionary-ru.jsonl.gz"

    @property
    def frequency(self) -> Path:
        return self.folder / "frequency-nl.txt"

    def wikdict(self, pair: str) -> Path:
        return self.folder / f"wikdict-{pair}.sqlite3"

    def molex(self) -> Path | None:
        """A GiGaNT-Molex zip put in the folder by hand, if there is one."""
        return next(iter(sorted(self.folder.glob("*[Mm]olex*.zip"))), None)

    def missing(self) -> list[Path]:
        paths = [self.english, self.dutch, self.russian, self.frequency, *map(self.wikdict, WIKDICT_PAIRS)]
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
    wanted: list[tuple[str, Path]] = [
        (f"{KAIKKI}/Dutch/kaikki.org-dictionary-Dutch.jsonl.gz", sources.english),
        (f"{KAIKKI}/downloads/nl/nl-extract.jsonl.gz", sources.dutch),
        (f"{KAIKKI}/downloads/ru/ru-extract.jsonl.gz", sources.russian),
        (FREQUENCY, sources.frequency),
    ]
    if refresh or any(not sources.wikdict(pair).exists() for pair in WIKDICT_PAIRS):
        release = latest_wikdict()
        wanted += [(f"{release}{pair}.sqlite3", sources.wikdict(pair)) for pair in WIKDICT_PAIRS]
    for url, target in wanted:
        if target.exists() and not refresh:
            continue
        say(f"downloading {url}")
        fetch(url, target)
