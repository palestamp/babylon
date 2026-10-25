from django.test import SimpleTestCase

from library.services import matching
from library.services.matching import Entry, LibraryIndex


def entry(id_, author, title, work=False):
    return Entry(id_, 1, author, title, is_work=work)


INDEX = LibraryIndex(
    [
        entry("b1", "Nikolai Gogol", "Мёртвые души"),
        entry("b2", "Andrei Platonov", "Котлован"),
        entry("b3", "Mircea Cărtărescu", "Solenoid"),
        entry("b4", "Louis-Ferdinand Céline", "Journey to the End of the Night"),
        entry("b5", "Thomas Bernhard", "Concrete"),
        entry("b6", "Thomas Bernhard", "Extinction"),
        entry("b7", "Sigizmund Krzhizhanovsky", "Memories of the Future"),
        entry("b8", "Fyodor Dostoevsky", "Бесы"),
        entry("b9", "Nikolai Gogol", "Шинель"),
        entry("w1", "Nikolai Gogol", "Шинель", work=True),
    ]
)


def ids(hits):
    return [h.entry.id for h in hits]


class TestSkeleton(SimpleTestCase):
    def test_scripts_and_spellings_meet(self):
        for a, b in [
            ("Гоголь", "Gogol'"),
            ("Гоголь", "Gogol"),
            ("Кржижановский", "Krzhizhanovsky"),
            ("Достоевский", "Dostoevsky"),
            ("Мёртвые", "Мертвые"),
            ("Cărtărescu", "Cartarescu"),
            ("Céline", "Celine"),
        ]:
            self.assertEqual(matching.skeleton_tokens(a), matching.skeleton_tokens(b), (a, b))

    def test_different_words_stay_different(self):
        self.assertNotEqual(matching.skeleton_tokens("Gogol"), matching.skeleton_tokens("Bulgakov"))


class TestSearch(SimpleTestCase):
    def test_author_in_either_script(self):
        self.assertEqual(sorted(ids(INDEX.search("Гоголь"))), ["b1", "b9"])
        self.assertEqual(sorted(ids(INDEX.search("Gogol'"))), ["b1", "b9"])

    def test_title_in_either_script(self):
        self.assertEqual(ids(INDEX.search("Kotlovan")), ["b2"])
        self.assertEqual(ids(INDEX.search("котлован")), ["b2"])

    def test_partial_and_reordered_input(self):
        self.assertEqual(ids(INDEX.search("Platonov Котлован")), ["b2"])
        self.assertEqual(ids(INDEX.search("Котлован Платонов"))[:1], ["b2"])
        self.assertEqual(ids(INDEX.search("end of the night journey")), ["b4"])

    def test_diacritics_and_case(self):
        self.assertEqual(ids(INDEX.search("cartarescu")), ["b3"])
        self.assertEqual(ids(INDEX.search("CÉLINE")), ["b4"])

    def test_misspelling(self):
        self.assertEqual(ids(INDEX.search("Dostoyevsky")), ["b8"])

    def test_same_work_as_book_and_inside_a_collection_is_one_hit(self):
        hit = INDEX.search("Шинель")[0]
        self.assertEqual(hit.entry.id, "b9")
        self.assertEqual([e.id for e in hit.also], ["w1"])

    def test_field_is_reported(self):
        self.assertEqual(INDEX.search("Kotlovan")[0].field, "title")
        self.assertEqual(INDEX.search("Platonov")[0].field, "author")
        self.assertEqual(INDEX.search("Platonov Kotlovan")[0].field, "author+title")

    def test_unknown_book(self):
        self.assertEqual(INDEX.search("Petty Demon"), [])

    def test_blank_query(self):
        self.assertEqual(INDEX.search("  !! "), [])


class TestLookup(SimpleTestCase):
    def test_exact_author_and_title_is_a_match(self):
        hits = INDEX.lookup("Andrei Platonov", "The Foundation Pit")
        self.assertEqual(matching.classify(hits), "none")
        hits = INDEX.lookup("Platonov", "Kotlovan")
        self.assertEqual(matching.classify(hits), "match")
        self.assertEqual(ids(hits), ["b2"])

    def test_title_only(self):
        self.assertEqual(matching.classify(INDEX.lookup("", "Solenoid")), "match")

    def test_author_only_with_two_books_is_ambiguous(self):
        hits = INDEX.lookup("Bernhard", "")
        self.assertEqual(sorted(ids(hits)), ["b5", "b6"])
        self.assertEqual(matching.classify(hits), "ambiguous")

    def test_right_title_wrong_author_is_not_a_clear_match(self):
        hits = INDEX.lookup("Someone Else", "Kotlovan")
        self.assertEqual(ids(hits), ["b2"])
        self.assertEqual(matching.classify(hits), "ambiguous")

    def test_nothing_found(self):
        self.assertEqual(matching.classify(INDEX.lookup("Sologub", "Мелкий бес")), "none")

    def test_empty_input(self):
        self.assertEqual(INDEX.lookup("", ""), [])
