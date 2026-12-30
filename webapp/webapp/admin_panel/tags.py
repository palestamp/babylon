"""Template filters of the admin's own templates (`{% load panel %}`, named in `TEMPLATES`)."""

from collections.abc import Iterable, Iterator
from typing import Any

from django import template
from django.utils.html import conditional_escape, format_html
from django.utils.safestring import SafeString, mark_safe
from django.utils.text import capfirst

register = template.Library()


@register.filter
def labelled(cells: Iterable[str], headers: Iterable[dict[str, Any]]) -> Iterator[SafeString]:
    """A list's row with its column's name on each cell, for the narrow layout (admin.css), and the roles of a table,
    which a browser forgets once CSS lays it out as something else. The tick box and the row's name need no label."""
    named = False
    for cell, header in zip(cells, headers, strict=False):  # (Django may add a cell without a header)
        html = conditional_escape(cell)
        tag = html[1:3]  # each is one whole <td> or <th>
        attributes = format_html(' role="{}"', "rowheader" if tag == "th" else "cell")
        if "action-checkbox-column" not in header.get("class_attrib", ""):
            if named:
                attributes += format_html(' data-label="{}"', capfirst(header["text"]))
            named = True
        yield mark_safe(html[:3] + attributes + html[3:])  # Django's own cell, already escaped
