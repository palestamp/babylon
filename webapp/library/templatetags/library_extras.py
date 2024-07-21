from django import template

register = template.Library()


def money(value):
    return "{:.2f}".format(float(int(value)) / 100.0)


register.filter("money", money)
