from django import template

register = template.Library()


@register.filter
def money(value):
    return "{:.2f}".format(float(int(value)) / 100.0)
