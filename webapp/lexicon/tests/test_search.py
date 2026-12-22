"""One box for every direction: Dutch (and its forms), English, Russian; words starting with it when nothing matches."""

from lexicon.dictionaries import DUTCH
from lexicon.services.search import Found, Results
from lexicon.services.search import search as search_in

from .sources import DutchCase


def lemmas(found: list[Found]) -> list[str]:
    return [item.entry.lemma for item in found]


def search(query: str) -> Results:
    return search_in(DUTCH, query)


class SearchTests(DutchCase):
    def test_a_dutch_word(self) -> None:
        results = search("Huis")
        self.assertEqual(lemmas(results.words), ["huis"])
        self.assertEqual(results.words[0].english, ["a house, home; residence"])
        self.assertEqual(results.words[0].russian, ["дом, здание", "жилище"])

    def test_an_inflected_form_finds_its_lemma(self) -> None:
        self.assertEqual(lemmas(search("liep").words), ["lopen"])
        self.assertEqual(lemmas(search("huizen").words), ["huis"])

    def test_an_english_word(self) -> None:
        results = search("house")
        self.assertEqual(lemmas(results.from_english), ["huis"])
        self.assertFalse(results.russian_query)

    def test_a_russian_word(self) -> None:
        results = search("Дом")
        self.assertTrue(results.russian_query)
        self.assertEqual(lemmas(results.from_russian), ["huis"])
        self.assertEqual(results.words, [])

    def test_words_starting_with_it_when_nothing_matches(self) -> None:
        results = search("gez")
        self.assertFalse(results.found)
        self.assertEqual(lemmas(results.near), ["gezellig"])
        self.assertEqual(lemmas(search("жил").near), ["huis"])

    def test_nothing(self) -> None:
        self.assertFalse(search("   ").found)
        results = search("xyzzy")
        self.assertFalse(results.found)
        self.assertEqual(results.near, [])
