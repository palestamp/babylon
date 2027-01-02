"""The dictionaries' pages: one search box per dictionary (its results swapped in by HTMX while typing), a word's page,
and for each dictionary a person's volume of saved words, their review and its statistics."""

import re
from collections import Counter

from django.contrib import messages
from django.contrib.auth.decorators import permission_required
from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpRequest, HttpResponse, HttpResponseBadRequest
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.cache import patch_vary_headers
from django.utils.http import url_has_allowed_host_and_scheme, urlencode
from django.views.decorators.http import require_GET, require_POST

from .access import ADD_MACHINE_TRANSLATION
from .dictionaries import DICTIONARIES, DUTCH, ENGLISH, Dictionary
from .models import Entry, SavedWord
from .services import google, memory, review, senses, stats, words
from .services.search import search

SHOWS = (("", "all"), (words.DUE, "due today"), (words.NOTED, "with notes"))  # the saved page, narrowed
ROW = re.compile(r"[a-z]-[0-9]+")  # where a result is listed (`search.Found.rows`)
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
    if results:
        words.mark_saved(current, user, results)
    context: dict[str, object] = {"dictionary": current, "query": query, "results": results}
    if request.headers.get("HX-Target") == "lexicon-results":
        response = render(request, "lexicon/partials/results.html", context)
    else:
        context |= _context(request, current, len(review.due(current, user)))
        recent = words.recent(current, user)
        twice = {lemma for lemma, count in Counter(one.lemma for one in recent).items() if count > 1}
        context |= {"recent": recent, "twice": twice, "empty": _empty(current)}
        response = render(request, "lexicon/home.html", context)
    # the results alone and the whole page share an address: going back must not show the one for the other
    patch_vary_headers(response, ["HX-Target"])
    return response


def _examples_url(request: HttpRequest) -> str:
    """The page with every quotation unfolded, or folded again if they are; the way back to Saved stays."""
    params = {name: str(value) for name, value in request.GET.items() if name != "examples"}
    if params.get("from") == "search":  # already looked up
        del params["from"]
    if request.GET.get("examples") != "all":
        params["examples"] = "all"
    return f"{request.path}?{urlencode(params)}" if params else request.path


def _word_page(
    request: HttpRequest, current: Dictionary, lemma: str, pos: str, extra: dict[str, object] | None = None
) -> HttpResponse:
    user = reader(request)
    detail = words.detail(current, user, lemma, pos)
    missing = google.missing(current, {gloss.lang for gloss in [*detail.english, *detail.russian]} | {*detail.machine})
    context = _context(request, current, len(review.due(current, user))) | {
        "d": detail,
        "entry": detail.entry,
        "lemma": lemma,
        "pos": pos,
        "kept": detail.kept,
        "needs_cue": words.needs_cue(current, detail.kept),
        "chosen": detail.chosen,
        "missing": missing,
        "google": google.available(),
        "all_examples": request.GET.get("examples") == "all",
        "examples_url": _examples_url(request),
        "back": _saved_url(current, _asked(request)) if request.GET.get("from") == "saved" else "",
        "commonness": words.commonness(detail.entry.rank),
    }
    return render(request, f"lexicon/words/{current.slug}.html", context | (extra or {}))


@require_GET
def word(request: HttpRequest, dictionary: str, lemma: str, pos: str) -> HttpResponse:
    current = dictionary_of(dictionary)
    response = _word_page(request, current, lemma, pos)
    if request.GET.get("from") == "search":  # the results' links say so; typing alone remembers nothing
        words.record_lookup(current, reader(request), lemma, pos)
    return response


def _keep(
    request: HttpRequest,
    current: Dictionary,
    kept: SavedWord | None,
    lemma: str,
    pos: str,
    extra: dict[str, object] | None = None,
) -> HttpResponse:
    """The save button, the note and the header's count, as they are now (HTMX swaps them in)."""
    context = {
        "dictionary": current,
        "lemma": lemma,
        "pos": pos,
        "kept": kept,
        "needs_cue": words.needs_cue(current, kept),
        "chosen": senses.chosen(current, kept),
        "due": len(review.due(current, reader(request))),
    }
    return render(request, "lexicon/partials/keep.html", context | (extra or {}))


def _hearts(
    request: HttpRequest, current: Dictionary, kept: SavedWord | None, lemma: str, pos: str, said: str = ""
) -> HttpResponse:
    """The word's hearts in the results, in each of the rows the one pressed named, and the header's count."""
    context = {
        "dictionary": current,
        "lemma": lemma,
        "pos": pos,
        "kept": kept,
        "needs_cue": words.needs_cue(current, kept),
        "said": said,
        "rows": [row for row in request.POST["rows"].split() if ROW.fullmatch(row)],
        "due": len(review.due(current, reader(request))),
    }
    return render(request, "lexicon/partials/hearts.html", context)


def _htmx(request: HttpRequest) -> bool:
    return request.headers.get("HX-Request") == "true"


def _back(request: HttpRequest, current: Dictionary, lemma: str, pos: str) -> HttpResponse:
    back = request.POST.get("next", "")
    if url_has_allowed_host_and_scheme(back, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        return redirect(back)
    return redirect("lexicon:word", current.slug, lemma, pos)


@require_POST
def save(request: HttpRequest, dictionary: str, lemma: str, pos: str) -> HttpResponse:
    current = dictionary_of(dictionary)
    if request.POST.get("intent") != "save":  # a page from before Save and Forget were told apart
        return HttpResponse("This page is out of date. Reload it.", status=409, content_type="text/plain")
    kept = words.save_word(current, reader(request), lemma, pos)
    if _htmx(request):
        if "rows" in request.POST:  # from the results
            return _hearts(request, current, kept, lemma, pos)
        return _keep(request, current, kept, lemma, pos)
    return _back(request, current, lemma, pos)


@require_POST
def forget(request: HttpRequest, dictionary: str, lemma: str, pos: str) -> HttpResponse:
    current = dictionary_of(dictionary)
    user = reader(request)
    pk = request.POST.get("saved", "")
    said = ""
    before = senses.chosen(current, words.saved_row(current, user, lemma, pos).first())
    try:
        if pk.isdigit():
            words.forget_word(current, user, int(pk), request.POST.get("version", ""))
    except words.Changed:
        said = "This word changed since this page was shown, so it is still saved. Check it, then forget it again."
    if _htmx(request):
        kept = words.saved_row(current, user, lemma, pos).first()
        if "rows" in request.POST:
            return _hearts(request, current, kept, lemma, pos, said)
        return _keep(request, current, kept, lemma, pos, {"said": said, "marks": [before] if before else []})
    if said:
        messages.warning(request, f"{lemma}: {said}")
    return _back(request, current, lemma, pos)


@require_POST
def sense(request: HttpRequest, dictionary: str, lemma: str, pos: str) -> HttpResponse:
    """Choose the meaning the word is reviewed by (`sense`: its digest), or none ("")."""
    current = dictionary_of(dictionary)
    if current != ENGLISH:
        raise Http404
    user = reader(request)
    saved_before = words.saved_row(current, user, lemma, pos).first()
    before = senses.chosen(current, saved_before)
    try:
        kept = words.choose_sense(current, user, lemma, pos, request.POST.get("sense", ""))
    except words.NoSuchMeaning:
        text = "The dictionary has changed since this page was shown. Reload it, then choose."
        return HttpResponse(text, status=409, content_type="text/plain")
    if not _htmx(request):
        return _back(request, current, lemma, pos)
    marks = [gloss for gloss in {before, senses.chosen(current, kept)} if gloss]
    # a note half written stays as it is; a word saved just now needs the field
    return _keep(request, current, kept, lemma, pos, {"marks": marks, "note_stays": saved_before is not None})


@require_POST
def pause(request: HttpRequest, dictionary: str, lemma: str, pos: str) -> HttpResponse:
    """Pause or resume the word's review (`paused`: 1 or 0, the state wanted)."""
    current = dictionary_of(dictionary)
    user = reader(request)
    pk, paused = request.POST.get("saved", ""), request.POST.get("paused")
    if paused not in ("0", "1"):
        return HttpResponseBadRequest("say whether to pause it")
    if pk.isdigit():
        words.set_paused(current, user, int(pk), paused == "1")
    if _htmx(request):
        kept = words.saved_row(current, user, lemma, pos).first()
        return _keep(request, current, kept, lemma, pos, {"managing": True, "note_stays": True})
    return _back(request, current, lemma, pos)


@require_POST
def note(request: HttpRequest, dictionary: str, lemma: str, pos: str) -> HttpResponse:
    current = dictionary_of(dictionary)
    user = reader(request)
    draft = request.POST.get("note", "")
    extra: dict[str, object] = {"noted": True}
    try:
        kept: SavedWord | None = words.set_note(current, user, lemma, pos, draft, request.POST.get("seen", ""))
    except words.Changed:
        kept = words.saved_row(current, user, lemma, pos).first()
        if kept is None and "seen" not in request.POST:
            raise Http404("not a saved word") from None
        extra = {"conflict": True, "draft": words.tidy_note(draft)}
    if _htmx(request):
        return _keep(request, current, kept, lemma, pos, extra)
    if "conflict" in extra:
        return _word_page(request, current, lemma, pos, extra)
    return redirect("lexicon:word", current.slug, lemma, pos)


@require_POST
@permission_required(ADD_MACHINE_TRANSLATION, raise_exception=True)
def translate(request: HttpRequest, dictionary: str, lemma: str, pos: str) -> HttpResponse:
    current = dictionary_of(dictionary)
    lang = request.POST.get("lang", "")
    entry = Entry.objects.using(current.slug).filter(lemma=lemma, pos=pos).first()
    if not google.available() or entry is None or lang not in current.translations or lang == current.language:
        raise Http404
    covered = {
        *words.trusted(current).filter(entry=entry).values_list("lang", flat=True),
        *google.stored(current, lemma, pos),
    }
    if lang in google.missing(current, covered):  # else a page from before it was translated: show what there is
        try:
            google.translate(current, entry, lang)
        except google.TranslationFailed:
            messages.error(request, "Google Translate didn't answer; try again later.")
    return redirect("lexicon:word", current.slug, lemma, pos)


def _place(text: str, show: str, page: str | int) -> dict[str, str]:
    """Where in a volume a person is (its search, filter and page), kept in the links to a word and back."""
    place = {"q": text.strip()[:200], "show": show if show in (words.DUE, words.NOTED) else "", "page": str(page)}
    return {name: value for name, value in place.items() if value and (name, value) != ("page", "1")}


def _asked(request: HttpRequest) -> dict[str, str]:
    return _place(*(request.GET.get(name, "") for name in ("q", "show", "page")))


def _saved_url(current: Dictionary, place: dict[str, str]) -> str:
    return reverse("lexicon:saved", args=[current.slug], query=place or None)


@require_GET
def saved(request: HttpRequest, dictionary: str) -> HttpResponse:
    current = dictionary_of(dictionary)
    user = reader(request)
    asked = _asked(request)
    text, show = asked.get("q", ""), asked.get("show", "")
    due = review.due(current, user)
    shelf = words.saved(current, user, text=text, show=show, page=asked.get("page", ""), due=due)
    page = shelf.page
    volumes = words.volumes(user)
    here = _place(text, show, page.number)
    context = _context(request, current, len(due)) | {
        "saved": shelf.words,
        "page": page,
        "total": next(volume.count for volume in volumes if volume.dictionary == current),
        "text": text,
        "show": show,
        "shows": [(name, label, _saved_url(current, _place(text, name, 1))) for name, label in SHOWS],
        "here": _saved_url(current, here),
        "opened": urlencode({"from": "saved"} | here),
        "earlier": _saved_url(current, _place(text, show, page.number - 1)) if page.has_previous() else "",
        "later": _saved_url(current, _place(text, show, page.number + 1)) if page.has_next() else "",
        "volumes": volumes,
        "next_on": None if due else review.next_due(current, user),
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
    word = review.answer(current, user, pk, knew=knew == "1", seen=request.POST.get("seen", ""))
    if request.headers.get("HX-Request") == "true":
        turn = review.turn(current, user)
        context = {"dictionary": current, "turn": turn, "due": turn.left, "oob": True}
        context["outcome"] = review.outcome(word, knew=knew == "1", after=turn)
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
