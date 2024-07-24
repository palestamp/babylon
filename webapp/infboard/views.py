from django.shortcuts import render

from dataclasses import dataclass, asdict


@dataclass
class Event:
    order: int
    label: str


def index(request):
    events = [
        Event(1, "first"),
        Event(2, "second"),
        Event(3, "third"),
        Event(4, "forth"),
    ]

    return render(request, "infboard/base.html", {"events": list(map(asdict, events))})
