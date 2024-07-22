import markdown

from django import template
from django.template.defaultfilters import stringfilter
from django.utils.safestring import mark_safe

register = template.Library()


@register.filter
@stringfilter
def render_markdown(value):
    md = markdown.Markdown(extensions=["fenced_code"])
    print(md.convert(value))
    return mark_safe(md.convert(value))


@register.filter
def money(value):
    return "{:.2f}".format(float(int(value)) / 100.0)
