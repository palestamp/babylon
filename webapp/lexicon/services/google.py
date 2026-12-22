"""Google Cloud Translation (Basic, v2) for an entry the open sources leave without a translation: asked on demand
from the word's page, stored for everyone (`MachineTranslation`), shown with Google's attribution as its terms ask
(https://cloud.google.com/translate/attribution). Off without `GOOGLE_TRANSLATE_API_KEY`. The first 500,000
characters a month are free, and a word is a few characters."""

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


def translate(dictionary: Dictionary, entry: Entry, lang: str) -> MachineTranslation:
    try:
        response = http_client.post_json(
            URL,
            json={"q": _phrase(entry), "source": dictionary.language, "target": lang, "format": "text"},
            headers={"X-goog-api-key": settings.GOOGLE_TRANSLATE_API_KEY},
        )
        text = response.json()["data"]["translations"][0]["translatedText"].strip()
    except (requests.RequestException, KeyError, IndexError, ValueError) as error:
        raise TranslationFailed(str(error)) from error
    if lang == "en":
        text = text.removeprefix("the ").removeprefix("The ")
    translation, _ = MachineTranslation.objects.update_or_create(
        dictionary=dictionary.slug, lemma=entry.lemma, pos=entry.pos, lang=lang, defaults={"text": text[:500]}
    )
    return translation
