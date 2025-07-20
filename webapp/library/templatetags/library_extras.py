from xml.etree import ElementTree
import re

import markdown
from markdown.extensions import Extension
from markdown.inlinepatterns import Pattern
from django import template
from django.template.defaultfilters import stringfilter
from django.utils.safestring import mark_safe
from django.utils.http import urlencode
from django.urls import reverse

register = template.Library()


@register.filter
@stringfilter
def render_markdown(value):
    md = markdown.Markdown(extensions=["fenced_code", TagsExtension()])
    return mark_safe(md.convert(value))


@register.filter
def money(value):
    return "{:.2f}".format(float(int(value)) / 100.0)


class TagPattern(Pattern):
    ANCESTOR_EXCLUDES = ("a",)

    def __init__(self, md):
        TAG_RE = r"(#[a-zA-Z0-9][a-zA-Z0-9-/]*)"
        super().__init__(TAG_RE, md)

    def handleMatch(self, m):
        tag = m.group(2)

        url = f"{reverse('library:book_list')}?{urlencode({'search': tag})}"
        return _build_link(label=tag, href=url)


class TagsExtension(Extension):
    def __init__(self, *args, **kwargs):
        from markdown.blockprocessors import HashHeaderProcessor

        # adds space between hash symbol and first letters to distinguish from tag that does not have this space
        HashHeaderProcessor.RE = re.compile(
            r"(?:^|\n)(?P<level>#{1,6}) (?P<header>(?:\\.|[^\\])*?)#*(?:\n|$)"
        )

        super().__init__(*args, **kwargs)

    def extendMarkdown(self, md):
        md.inlinePatterns.register(TagPattern(md), "tag", 100)


def _build_link(label, href, classes=None):
    el = ElementTree.Element("a")
    el.text = label
    el.set("href", href)
    if classes:
        el.set("class", classes)
    return el
