"""One box for every direction: Dutch (and its forms), English, Russian; words starting with it when nothing matches."""

from lexicon.dictionaries import DUTCH
from lexicon.models import Entry, Form, Term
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

    def test_a_word_given_back_comes_after_a_direct_translation(self) -> None:
        # жаба gives pad back; make a rarer word its direct translation
        gezellig = Entry.objects.using(DUTCH.slug).get(lemma="gezellig")
        Term.objects.using(DUTCH.slug).create(entry=gezellig, lang="ru", key="жаба", weight=1)
        self.assertEqual(lemmas(search("жаба").from_russian), ["gezellig", "pad"])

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


class FormReasonTests(DutchCase):
    def why(self, query: str) -> str:
        return search(query).words[0].via

    def test_a_form_says_why_it_matched_without_the_person(self) -> None:
        # one of its rows says only "past": that doesn't contradict "singular"
        self.assertEqual(self.why("liep"), "liep · past singular of lopen")
        self.assertEqual(self.why("huizen"), "huizen · plural of huis")
        self.assertEqual(self.why("gelopen"), "gelopen · past participle of lopen")
        self.assertEqual(self.why("groter"), "groter · comparative of groot")
        self.assertEqual(self.why("lopen"), "")  # the word itself

    def test_rows_that_disagree_say_only_form_of(self) -> None:
        huis = Entry.objects.using(DUTCH.slug).get(lemma="huis", pos="noun")
        for tags in ("definite positive singular", "indefinite positive plural"):
            Form.objects.using(DUTCH.slug).create(entry=huis, form="huize", key="huize", tags=tags, source="t")
        self.assertEqual(self.why("huize"), "huize · form of huis")

    def test_a_row_that_names_no_inflection_says_only_form_of(self) -> None:
        self.assertEqual(self.why("grote"), "grote · form of groot")  # its tags: "definite positive"

    def test_molex_tags_are_read(self) -> None:
        lopen = Entry.objects.using(DUTCH.slug).get(lemma="lopen")
        tags = "VRB(finiteness=fin,mood=ind,tense=past,NA=sg,PA=1)"
        Form.objects.using(DUTCH.slug).create(entry=lopen, form="liepte", key="liepte", tags=tags, source="molex")
        self.assertEqual(self.why("liepte"), "liepte · past singular of lopen")


class ReadAnotherWayTests(DutchCase):
    def test_an_article_to_and_punctuation_are_set_aside(self) -> None:
        for query, reading in (("het huis", "huis"), ("'t huis", "huis"), ("“huis,”", "huis"), ("to lopen", "lopen")):
            with self.subTest(query=query):
                results = search(query)
                self.assertEqual((results.reading, lemmas(results.words)), (reading, [reading]))

    def test_a_real_entry_of_two_words_wins(self) -> None:
        Entry.objects.using(DUTCH.slug).create(lemma="de facto", key="de facto", pos="adv")
        results = search("de facto")
        self.assertEqual((results.reading, lemmas(results.words)), ("", ["de facto"]))
        results = search("de fa")  # still on the way to it
        self.assertEqual((results.reading, lemmas(results.near)), ("", ["de facto"]))

    def test_words_starting_with_what_is_left(self) -> None:
        results = search("de gez")
        self.assertEqual((results.reading, lemmas(results.near)), ("gez", ["gezellig"]))

    def test_nothing_left_to_say(self) -> None:
        self.assertEqual(search("de xyzzy").reading, "")
        self.assertEqual(search("...").reading, "")
