import html
import re

import markdown
from markdown.extensions import Extension
from django import template
from django.template.defaultfilters import stringfilter
from django.utils.safestring import mark_safe

register = template.Library()


@register.filter
@stringfilter
def render_markdown(value):
    md = markdown.Markdown(extensions=["fenced_code", StrictHeadingExtension()])
    return mark_safe(md.convert(value))


@register.filter
def bold_labels(value):
    """Emphasise the `Vibe:` / `Good to know:` / `Similar to:` lead-ins of generated descriptions."""
    return mark_safe(
        re.sub(r"<p>(Vibe|Good to know|Similar to):", r'<p><strong class="desc-label">\1:</strong>', value)
    )


@register.filter
def search_snippet(value):
    """A description snippet from the search (hits between \\x02 and \\x03) as plain text with the hits in <mark>."""
    text = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", value)  # markdown links keep their text
    text = re.sub(r"[*_`]+|^[#>]+ ?", "", text, flags=re.MULTILINE)
    return mark_safe(html.escape(text, quote=False).replace("\x02", "<mark>").replace("\x03", "</mark>"))


@register.filter
def money(value):
    return "{:.2f}".format(float(int(value)) / 100.0)


class StrictHeadingExtension(Extension):
    def __init__(self, *args, **kwargs):
        from markdown.blockprocessors import HashHeaderProcessor
        # requires a space after the hash symbol so a stray `#word` is not turned into a heading
        HashHeaderProcessor.RE = re.compile(r'(?:^|\n)(?P<level>#{1,6}) (?P<header>(?:\\.|[^\\])*?)#*(?:\n|$)')

        super().__init__(*args, **kwargs)

    def extendMarkdown(self, md):
        pass


@register.inclusion_tag("library/partials/book_description.html")
def book_description(book, lists=None, chips=True):
    """Book description as markdown, preceded by `@list-slug` chips.

    Pass `chips=False` where the lists are shown elsewhere. Pass `lists` explicitly (e.g. the detail view's queryset), otherwise they
    come from `book.list_assignments` (prefetch it to avoid N+1 on listings).
    """
    if lists is None:
        lists = [a.list for a in book.list_assignments.all()]
    # set by Book.objects.search; only worth showing when the description itself matched
    snippet = getattr(book, "search_snippet", None)
    return {"book": book, "lists": lists, "chips": chips, "snippet": snippet if snippet and "\x02" in snippet else None}
