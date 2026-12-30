import html
import re
import threading
import typing as t
from collections.abc import Iterable
from urllib.parse import urlsplit
from xml.etree.ElementTree import Element

import markdown
from django import template
from django.template.defaultfilters import stringfilter
from django.utils.safestring import mark_safe
from markdown.blockprocessors import HashHeaderProcessor
from markdown.extensions import Extension
from markdown.treeprocessors import Treeprocessor

from ..models import Book, List

register = template.Library()


@register.filter
@stringfilter
def render_markdown(value: str) -> str:
    # Markdown instances are not thread-safe: one per thread, reset between conversions
    md = getattr(_local, "md", None)
    if md is None:
        md = _local.md = markdown.Markdown(extensions=["fenced_code", SafeMarkdownExtension()])
    md.reset()
    return mark_safe(md.convert(value))


@register.filter
def bold_labels(value: str) -> str:
    """Emphasise the `Vibe:` / `Good to know:` / `Similar to:` lead-ins of generated descriptions."""
    return mark_safe(
        re.sub(r"<p>(Vibe|Good to know|Similar to):", r'<p><strong class="desc-label">\1:</strong>', value)
    )


@register.filter
def search_snippet(value: str) -> str:
    """A description snippet from the search (hits between \\x02 and \\x03) as plain text with the hits in <mark>."""
    text = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", value)  # markdown links keep their text
    text = re.sub(r"[*_`]+|^[#>]+ ?", "", text, flags=re.MULTILINE)
    return mark_safe(html.escape(text, quote=False).replace("\x02", "<mark>").replace("\x03", "</mark>"))


@register.filter
def money(value: int | str) -> str:
    return f"{float(int(value)) / 100.0:.2f}"


_local = threading.local()
_SAFE_SCHEMES = {"http", "https", "mailto"}


class StrictHeadingProcessor(HashHeaderProcessor):
    # requires a space after the hash symbol so a stray `#word` is not turned into a heading
    RE = re.compile(r"(?:^|\n)(?P<level>#{1,6}) (?P<header>(?:\\.|[^\\])*?)#*(?:\n|$)")


class SafeUrlTreeprocessor(Treeprocessor):
    """Drops link and image targets whose scheme is not http, https or mailto (relative URLs are kept)."""

    def run(self, root: Element) -> None:
        for el in root.iter():
            for attr in ("href", "src"):
                url = el.get(attr)
                if url is not None and not self._is_safe(url):
                    del el.attrib[attr]

    @staticmethod
    def _is_safe(url: str) -> bool:
        # browsers ignore whitespace and control characters inside the scheme
        url = re.sub(r"[\x00-\x20\x7f]+", "", html.unescape(url))
        try:
            scheme = urlsplit(url).scheme.lower()
        except ValueError:
            return False
        return not scheme or scheme in _SAFE_SCHEMES


class SafeMarkdownExtension(Extension):
    """Escapes raw HTML (blocks and inline), restricts URL schemes and requires a space after `#` in headings."""

    def extendMarkdown(self, md: markdown.Markdown) -> None:
        md.preprocessors.deregister("html_block")
        md.inlinePatterns.deregister("html")
        md.parser.blockprocessors.register(StrictHeadingProcessor(md.parser), "hashheader", 70)
        md.treeprocessors.register(SafeUrlTreeprocessor(md), "safe_urls", 0)


@register.inclusion_tag("library/partials/book_description.html")
def book_description(book: Book, lists: Iterable[List] | None = None, chips: bool = True) -> dict[str, t.Any]:
    """Book description as markdown, preceded by chips with the names of its lists (two, and the rest when asked for).

    Pass `chips=False` where the lists are shown elsewhere. Pass `lists` explicitly (e.g. the detail view's queryset), otherwise they
    come from `book.list_assignments` (prefetch it to avoid N+1 on listings).
    """
    if lists is None:
        lists = [a.list for a in book.list_assignments.all()]
    # set by Book.objects.search; only worth showing when the description itself matched
    snippet = getattr(book, "search_snippet", None)
    return {"book": book, "lists": lists, "chips": chips, "snippet": snippet if snippet and "\x02" in snippet else None}
