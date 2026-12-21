"""One box for every direction: Dutch (and its forms), English, Russian; words starting with it when nothing matches."""

from dictionary.services.search import Found, search

from .sources import DictionaryCase


def lemmas(found: list[Found]) -> list[str]:
    return [item.entry.lemma for item in found]


class SearchTests(DictionaryCase):
    def test_a_dutch_word(self) -> None:
        results = search("Huis")
        self.assertEqual(lemmas(results.dutch), ["huis"])
        self.assertEqual(results.dutch[0].english, ["a house, home; residence"])
        self.assertEqual(results.dutch[0].russian, ["дом, здание", "жилище"])

    def test_an_inflected_form_finds_its_lemma(self) -> None:
        self.assertEqual(lemmas(search("liep").dutch), ["lopen"])
        self.assertEqual(lemmas(search("huizen").dutch), ["huis"])

    def test_an_english_word(self) -> None:
        results = search("house")
        self.assertEqual(lemmas(results.from_english), ["huis"])
        self.assertFalse(results.russian_query)

    def test_a_russian_word(self) -> None:
        results = search("Дом")
        self.assertTrue(results.russian_query)
        self.assertEqual(lemmas(results.from_russian), ["huis"])
        self.assertEqual(results.dutch, [])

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
