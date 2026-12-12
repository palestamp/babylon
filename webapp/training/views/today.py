from django.http import HttpRequest, HttpResponse
from django.shortcuts import render


def home(request: HttpRequest) -> HttpResponse:
    """Today's training. Empty until workouts can be logged."""
    return render(request, "training/home.html")
