import base64
import logging
import typing as t
from dataclasses import dataclass

from agents import Agent, ModelSettings, RunConfig, Runner, WebSearchTool
from agents.models.openai_provider import OpenAIProvider
from django.conf import settings
from openai.types.shared import Reasoning
from pydantic import BaseModel

from ..models import Book
from .ai import AIUnavailable, get_async_client
from .ai.prompts import TOC_READER_INSTRUCTIONS, WORKS_RESEARCHER_INSTRUCTIONS

logger = logging.getLogger(__name__)


class FoundWork(BaseModel):
    title: str
    start_page: t.Optional[int] = None


class WorksResult(BaseModel):
    works: list[FoundWork]
    source_url: t.Optional[str] = None


@dataclass
class WorkCandidate:
    title: str
    number_of_pages: t.Optional[int] = None


def _agent(name: str, instructions: str, *, search: bool) -> Agent:
    """Built per call so the model comes from settings at call time."""
    return Agent(
        name=name,
        instructions=instructions,
        model=settings.AI_WORKS_MODEL,
        tools=[WebSearchTool(search_context_size="medium")] if search else [],
        output_type=WorksResult,
        model_settings=ModelSettings(store=False, reasoning=Reasoning(effort="low")),
    )


def _run(agent: Agent, input: t.Any) -> WorksResult:
    """Run an agent with the shared client config. Raises AIUnavailable without a key."""
    run_config = RunConfig(
        model_provider=OpenAIProvider(openai_client=get_async_client()),
        tracing_disabled=True,
    )
    result = Runner.run_sync(agent, input=input, run_config=run_config)
    output: WorksResult = result.final_output
    return output


def derive_page_counts(
    found: list[FoundWork], total_pages: t.Optional[int]
) -> list[WorkCandidate]:
    """Turn start pages into per-work page counts.

    A work spans from its start page up to the next work's start page; the last
    one runs to the end of the book. Counts that don't make sense (missing or
    non-increasing start pages, pages past the end of the book) become None.
    """
    candidates = []
    for i, work in enumerate(found):
        pages, reason = None, None
        start = work.start_page
        if start is None:
            reason = "no start page found"
        elif i + 1 < len(found):
            end = found[i + 1].start_page
            if end is None:
                reason = "next work has no start page"
            else:
                pages = end - start
        elif total_pages:
            pages = total_pages - start + 1
        else:
            reason = "last work and the book has no page count"

        if pages is not None and start is not None and (
            pages <= 0 or (total_pages and start > total_pages)
        ):
            reason = f"start pages not usable (start={start}, pages={pages}, book pages={total_pages})"
            pages = None

        if pages is None:
            logger.info("work %r: no page count (%s)", work.title, reason)
        else:
            logger.info("work %r: %d pages (starts at %s)", work.title, pages, start)
        candidates.append(WorkCandidate(title=work.title.strip(), number_of_pages=pages))
    return [c for c in candidates if c.title]


def _describe_edition(book: Book) -> str:
    parts = [f"{book.title} by {book.author}"]
    for label, value in (
        ("ISBN", book.isbn),
        ("publisher", book.publisher),
        ("published", book.publish_year),
        ("pages", book.number_of_pages),
    ):
        if value:
            parts.append(f"{label}: {value}")
    return ", ".join(parts)


def find_works(book: Book) -> tuple[list[WorkCandidate], t.Optional[str]]:
    """Look up the works of a book; returns (candidates, error message)."""
    prompt = (
        f"I have this edition: {_describe_edition(book)}. List the stories / "
        "chapters in this book in table-of-contents order, with the page each "
        "one starts on in this edition if available."
    )
    try:
        output = _run(
            _agent("Book refinery", WORKS_RESEARCHER_INSTRUCTIONS, search=True), prompt
        )
    except AIUnavailable:
        logger.warning("works lookup unavailable for book %s", book.pk, exc_info=True)
        return [], "Works lookup needs OPENAI_API_KEY."
    except Exception:
        logger.exception("works lookup failed for book %s", book.pk)
        return [], "Works lookup failed. Please try again."

    with_start = sum(1 for w in output.works if w.start_page is not None)
    logger.info(
        "works lookup for book %s (%s) with %s: %d works, %d with a start page, source: %s",
        book.pk, book.title, settings.AI_WORKS_MODEL,
        len(output.works), with_start, output.source_url,
    )
    candidates = derive_page_counts(output.works, book.number_of_pages)
    logger.info(
        "works lookup for book %s: %d of %d works got a page count",
        book.pk, sum(1 for c in candidates if c.number_of_pages), len(candidates),
    )
    if not candidates:
        return [], "No works found for this book."
    return candidates, None


def scan_works(
    book: Book, images: list[tuple[bytes, str]]
) -> tuple[list[WorkCandidate], t.Optional[str]]:
    """Read works from photos of a table of contents; images are (bytes, content type)."""
    content: list[t.Any] = [
        {
            "type": "input_text",
            "text": f"Table of contents of this edition: {_describe_edition(book)}.",
        }
    ]
    for data, content_type in images:
        encoded = base64.b64encode(data).decode()
        content.append(
            {
                "type": "input_image",
                "image_url": f"data:{content_type};base64,{encoded}",
                "detail": "high",
            }
        )
    try:
        output = _run(
            _agent("TOC reader", TOC_READER_INSTRUCTIONS, search=False),
            [{"role": "user", "content": content}],
        )
    except AIUnavailable:
        logger.warning("contents scan unavailable for book %s", book.pk, exc_info=True)
        return [], "Reading the photos needs OPENAI_API_KEY."
    except Exception:
        logger.exception("contents scan failed for book %s", book.pk)
        return [], "Reading the photos failed. Please try again."

    candidates = derive_page_counts(output.works, book.number_of_pages)
    logger.info(
        "contents scan for book %s: %d photos, %d works, %d with a page count",
        book.pk, len(images), len(candidates),
        sum(1 for c in candidates if c.number_of_pages),
    )
    if not candidates:
        return [], "No works found in the photos."
    return candidates, None
