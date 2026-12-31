from django import template

from planner import palette

register = template.Library()


@register.filter
def series_style(color: str) -> str:
    """Week blocks and the picker show all three colours. A custom colour uses the original CSS tint."""
    swatch = palette.BY_COLOR.get(color.lower())
    if swatch is None:
        return f"--series: {color}"
    return f"--series: {swatch.color}; --fill: {swatch.fill}; --bar: {swatch.edge}"


@register.filter
def series_edge(color: str) -> str:
    swatch = palette.BY_COLOR.get(color.lower())
    return swatch.edge if swatch else color
