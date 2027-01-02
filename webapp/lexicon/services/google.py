"""Google Cloud Translation (Basic, v2) for an entry the open sources leave without a translation: asked on demand
from the word's page, stored for everyone (`MachineTranslation`), shown with Google's attribution as its terms ask
(https://cloud.google.com/translate/attribution). Off without `GOOGLE_TRANSLATE_API_KEY`. The first 500,000
characters a month are free, and a word is a few characters."""

from collections.abc import Iterable

import requests
from django.conf import settings

from webapp import http_client

from ..dictionaries import Dictionary
from ..models import Entry, MachineTranslation

URL = "https://translation.googleapis.com/language/translate/v2"


class TranslationFailed(Exception):
    pass


def available() -> bool:
    return bool(settings.GOOGLE_TRANSLATE_API_KEY)


def _phrase(entry: Entry) -> str:
    """What is sent: a noun with its article (`de pad`, the toad, not the path), anything else as it is."""
    return f"{entry.article} {entry.lemma}" if entry.article in {"de", "het"} else entry.lemma


def stored(dictionary: Dictionary, lemma: str, pos: str) -> dict[str, str]:
    """What Google gave for a word before, by language."""
    translations = MachineTranslation.objects.filter(dictionary=dictionary.slug, lemma=lemma, pos=pos)
    return dict(translations.exclude(text="").values_list("lang", "text"))


def translated(dictionary: Dictionary, lemmas: Iterable[str]) -> set[tuple[str, str]]:
    """Of the words spelt so, those (lemma, part of speech) Google gave something for before."""
    translations = MachineTranslation.objects.filter(dictionary=dictionary.slug, lemma__in=set(lemmas))
    return set(translations.exclude(text="").values_list("lemma", "pos"))


def missing(dictionary: Dictionary, covered: Iterable[str]) -> list[str]:
    """The languages a word may be asked of Google in: those the dictionary translates into (never its own) that
    neither a trusted meaning nor a stored translation covers. The page offers these and the server answers no other."""
    have = set(covered)
    return [lang for lang in dictionary.translations if lang != dictionary.language and lang not in have]


def translate(dictionary: Dictionary, entry: Entry, lang: str) -> MachineTranslation:
    try:
        response = http_client.post_json(
            URL,
            json={"q": _phrase(entry), "source": dictionary.language, "target": lang, "format": "text"},
            headers={"X-goog-api-key": settings.GOOGLE_TRANSLATE_API_KEY},
        )
        text = response.json()["data"]["translations"][0]["translatedText"].strip()
    except (requests.RequestException, KeyError, IndexError, TypeError, AttributeError, ValueError) as error:
        raise TranslationFailed(str(error)) from error
    if lang == "en":
        text = text.removeprefix("the ").removeprefix("The ")
    if not text:
        raise TranslationFailed("an empty translation")
    translation, created = MachineTranslation.objects.get_or_create(
        dictionary=dictionary.slug, lemma=entry.lemma, pos=entry.pos, lang=lang, defaults={"text": text[:500]}
    )
    if not created and not translation.text:  # an empty answer, kept before those were refused
        translation.text = text[:500]
        translation.save(update_fields=["text"])
    return translation
