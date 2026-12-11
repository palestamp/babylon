"""Compact tab-separated output for MCP tools (a row costs about 15 tokens, JSON about 60)."""

from collections.abc import Iterable, Sequence


def cell(value: object) -> str:
    """One TSV cell: `-` for nothing, tabs and line breaks flattened to spaces."""
    text = "" if value is None else str(value)
    return " ".join(text.split()) or "-"


def tsv(header: Sequence[str], rows: Iterable[Sequence[object]]) -> str:
    return "\n".join("\t".join(cell(v) for v in row) for row in (header, *rows))
