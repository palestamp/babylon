"""The dictionaries' pages: one search box per dictionary (its results swapped in by HTMX while typing), a word's page,
and for each dictionary a person's volume of saved words, their review and its statistics."""

from django.contrib import messages
from django.contrib.auth.decorators import permission_required
from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpRequest, HttpResponse, HttpResponseBadRequest
from django.shortcuts import redirect, render
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_GET, require_POST

from .access import ADD_MACHINE_TRANSLATION
from .dictionaries import DICTIONARIES, DUTCH, Dictionary
from .models import Entry, Language, SavedWord
from .services import google, memory, review, stats, words
from .services.search import search

LAST_USED = "lexicon_dictionary"  # the session's, so `/lexicon/` opens the dictionary used last


def reader(request: HttpRequest) -> User:
    """The person signed in (every page is behind the login, so there is one)."""
    user = request.user
    if not isinstance(user, User):
        raise PermissionDenied
    return user


def dictionary_of(slug: str) -> Dictionary:
    dictionary = DICTIONARIES.get(slug)
    if dictionary is None:
        raise Http404("no such dictionary")
    return dictionary


def _context(request: HttpRequest, current: Dictionary, due: int) -> dict[str, object]:
    """What the header of every page needs (`due`: the words to review); remembers the dictionary for the next visit."""
    if request.session.get(LAST_USED) != current.slug:
        request.session[LAST_USED] = current.slug
    return {"dictionary": current, "dictionaries": list(DICTIONARIES.values()), "due": due}


def _empty(current: Dictionary) -> bool:
    return not Entry.objects.using(current.slug).exists()


@require_GET
def index(request: HttpRequest) -> HttpResponse:
    last = request.session.get(LAST_USED)
    return redirect("lexicon:home", last if last in DICTIONARIES else DUTCH.slug)


@require_GET
def home(request: HttpRequest, dictionary: str) -> HttpResponse:
    current = dictionary_of(dictionary)
    user = reader(request)
    query = request.GET.get("q", "").strip()[:200]
    results = search(current, query) if query else None
    context: dict[str, object] = {"dictionary": current, "query": query, "results": results}
    if request.headers.get("HX-Target") == "lexicon-results":
        return render(request, "lexicon/partials/results.html", context)
    context |= _context(request, current, review.standing(current, user).due)
    context |= {"recent": words.recent(current, user), "empty": _empty(current)}
    return render(request, "lexicon/home.html", context)


@require_GET
def word(request: HttpRequest, dictionary: str, lemma: str, pos: str) -> HttpResponse:
    current = dictionary_of(dictionary)
    user = reader(request)
    detail = words.detail(current, user, lemma, pos)
    if request.GET.get("from") == "search":  # the results' links say so; typing alone remembers nothing
        words.record_lookup(current, user, lemma, pos)
    missing = [
        lang
        for lang, glosses in ((Language.ENGLISH, detail.english), (Language.RUSSIAN, detail.russian))
        if lang in current.translations and lang != current.language and not glosses and lang not in detail.machine
    ]
    context = _context(request, current, review.standing(current, user).due) | {
        "d": detail,
        "entry": detail.entry,
        "lemma": lemma,
        "pos": pos,
        "kept": detail.kept,
        "missing": missing,
        "google": google.available(),
        "commonness": words.commonness(detail.entry.rank),
    }
    return render(request, f"lexicon/words/{current.slug}.html", context)


def _keep(request: HttpRequest, current: Dictionary, kept: SavedWord | None, lemma: str, pos: str) -> HttpResponse:
    """The save button, the note and the header's count, as they are now (HTMX swaps them in)."""
    context = {
        "dictionary": current,
        "lemma": lemma,
        "pos": pos,
        "kept": kept,
        "noted": "note" in request.POST,
        "due": review.standing(current, reader(request)).due,
    }
    return render(request, "lexicon/partials/keep.html", context)


@require_POST
def save(request: HttpRequest, dictionary: str, lemma: str, pos: str) -> HttpResponse:
    current = dictionary_of(dictionary)
    kept = words.toggle_saved(current, reader(request), lemma, pos)
    if request.headers.get("HX-Request") == "true":
        return _keep(request, current, kept, lemma, pos)
    back = request.POST.get("next", "")
    if url_has_allowed_host_and_scheme(back, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        return redirect(back)
    return redirect("lexicon:word", current.slug, lemma, pos)


@require_POST
def note(request: HttpRequest, dictionary: str, lemma: str, pos: str) -> HttpResponse:
    current = dictionary_of(dictionary)
    kept = words.set_note(current, reader(request), lemma, pos, request.POST.get("note", ""))
    if request.headers.get("HX-Request") == "true":
        return _keep(request, current, kept, lemma, pos)
    return redirect("lexicon:word", current.slug, lemma, pos)


@require_POST
@permission_required(ADD_MACHINE_TRANSLATION, raise_exception=True)
def translate(request: HttpRequest, dictionary: str, lemma: str, pos: str) -> HttpResponse:
    current = dictionary_of(dictionary)
    lang = request.POST.get("lang", "")
    entry = Entry.objects.using(current.slug).filter(lemma=lemma, pos=pos).first()
    if not google.available() or entry is None or lang not in current.translations or lang == current.language:
        raise Http404
    try:
        google.translate(current, entry, lang)
    except google.TranslationFailed:
        messages.error(request, "Google Translate didn't answer; try again later.")
    return redirect("lexicon:word", current.slug, lemma, pos)


@require_GET
def saved(request: HttpRequest, dictionary: str) -> HttpResponse:
    current = dictionary_of(dictionary)
    user = reader(request)
    standing = review.standing(current, user)
    context = _context(request, current, standing.due) | {
        "saved": words.saved(current, user),
        "volumes": words.volumes(user),
        "next_on": standing.next_on,
    }
    return render(request, "lexicon/saved.html", context)


@require_GET
def review_page(request: HttpRequest, dictionary: str) -> HttpResponse:
    current = dictionary_of(dictionary)
    turn = review.turn(current, reader(request))
    context = _context(request, current, turn.left) | {"turn": turn}
    return render(request, "lexicon/review.html", context)


@require_POST
def review_answer(request: HttpRequest, dictionary: str, pk: int) -> HttpResponse:
    current = dictionary_of(dictionary)
    user = reader(request)
    knew = request.POST.get("knew")
    if knew not in ("0", "1"):
        return HttpResponseBadRequest("say whether you knew it")
    review.answer(current, user, pk, knew=knew == "1", seen=request.POST.get("seen", ""))
    if request.headers.get("HX-Request") == "true":
        turn = review.turn(current, user)
        context = {"dictionary": current, "turn": turn, "due": turn.left, "oob": True}
        return render(request, "lexicon/partials/review.html", context)
    return redirect("lexicon:review", current.slug)


@require_GET
def stats_page(request: HttpRequest, dictionary: str) -> HttpResponse:
    current = dictionary_of(dictionary)
    figures = stats.stats(current, reader(request))
    context = _context(request, current, figures.due) | {
        "stats": figures,
        "aim": round(100 * memory.RETENTION),
        "recent": stats.RECENT,
    }
    return render(request, "lexicon/stats.html", context)
