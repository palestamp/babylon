"""The dictionary's pages: one search box (and its results, swapped in by HTMX while typing), a word's page, and the
words a person saved."""

from django.contrib import messages
from django.contrib.auth.decorators import permission_required
from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_GET, require_POST

from .access import ADD_MACHINE_TRANSLATION
from .models import Entry, Language
from .routers import DATABASE
from .services import google, words
from .services.search import search


def reader(request: HttpRequest) -> User:
    """The person signed in (every page is behind the login, so there is one)."""
    user = request.user
    if not isinstance(user, User):
        raise PermissionDenied
    return user


def _empty() -> bool:
    return not Entry.objects.using(DATABASE).exists()


@require_GET
def home(request: HttpRequest) -> HttpResponse:
    user = reader(request)
    query = request.GET.get("q", "").strip()[:200]
    results = search(query) if query else None
    context: dict[str, object] = {"query": query, "results": results}
    if request.headers.get("HX-Target") == "dutch-results":
        return render(request, "dutch/partials/results.html", context)
    context |= {"recent": words.recent(user), "empty": _empty()}
    return render(request, "dutch/home.html", context)


@require_GET
def word(request: HttpRequest, lemma: str, pos: str) -> HttpResponse:
    user = reader(request)
    detail = words.detail(user, lemma, pos)
    if request.GET.get("from") == "search":  # the results' links say so; typing alone remembers nothing
        words.record_lookup(user, lemma, pos)
    missing = [
        lang
        for lang, glosses in ((Language.ENGLISH, detail.english), (Language.RUSSIAN, detail.russian))
        if not glosses and lang not in detail.machine
    ]
    return render(
        request,
        "dutch/word.html",
        {"d": detail, "entry": detail.entry, "missing": missing, "google": google.available()},
    )


@require_POST
def save(request: HttpRequest, lemma: str, pos: str) -> HttpResponse:
    saved = words.toggle_saved(reader(request), lemma, pos)
    if request.headers.get("HX-Request") == "true":
        return render(request, "dutch/partials/save.html", {"lemma": lemma, "pos": pos, "saved": saved})
    back = request.POST.get("next", "")
    if not url_has_allowed_host_and_scheme(back, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        back = reverse("dutch:word", args=[lemma, pos])
    return redirect(back)


@require_POST
@permission_required(ADD_MACHINE_TRANSLATION, raise_exception=True)
def translate(request: HttpRequest, lemma: str, pos: str) -> HttpResponse:
    lang = request.POST.get("lang", "")
    entry = Entry.objects.using(DATABASE).filter(lemma=lemma, pos=pos).first()
    if not google.available() or entry is None or lang not in Language.values:
        raise Http404
    try:
        google.translate(entry, lang)
    except google.TranslationFailed:
        messages.error(request, "Google Translate didn't answer; try again later.")
    return redirect("dutch:word", lemma, pos)


@require_GET
def saved(request: HttpRequest) -> HttpResponse:
    return render(request, "dutch/saved.html", {"saved": words.saved(reader(request))})
