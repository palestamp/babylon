"""Compact tab-separated output for the MCP tools (a row costs about 15 tokens, JSON about 60)."""

from collections.abc import Iterable, Sequence

from ..services.catalogue import CatalogueError

PAGE_ROWS = 1000  # rows per library_snapshot page, about 15k tokens


def cell(value: object) -> str:
    """One TSV cell: `-` for nothing, tabs and line breaks flattened to spaces."""
    text = "" if value is None else str(value)
    return " ".join(text.split()) or "-"


def tsv(header: Sequence[str], rows: Iterable[Sequence[object]]) -> str:
    return "\n".join("\t".join(cell(v) for v in row) for row in (header, *rows))


def count(n: int) -> str:
    return f"{n:,}"


def page_lines(total: int, offset: int, shown: int, label: str = "rows") -> list[str]:
    """Footer lines that say a page is partial, with the cursor for the next one (none for the last page)."""
    if offset + shown >= total:
        return []
    return [
        f"showing {count(shown)} of {count(total)} {label} from {count(offset)}",
        "truncated: true",
        f"next_cursor: {offset + shown}",
    ]


def parse_cursor(cursor: object) -> int:
    """The offset a cursor from a previous page stands for."""
    try:
        offset = int(str(cursor or 0))
    except ValueError:
        offset = -1
    if offset < 0:
        raise CatalogueError(
            f'Bad cursor "{cursor}"; pass the next_cursor value from the previous page, or leave it out for the first.'
        )
    return offset
