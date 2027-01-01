"""The conjugation table, and the regular pattern for a verb no source conjugates. Pure: no database."""

from django.test import SimpleTestCase

from lexicon.normalize import is_cyrillic, key, strip_stress
from lexicon.services.conjugation import build, generate

LOPEN = [
    ("loop", "first-person present singular"),
    ("liep", "first-person past singular"),
    ("loopt", "present second-person singular"),
    ("loop", "present second-person singular"),  # with inversion: the first one wins
    ("liep", "past second-person singular"),
    ("loopt", "Flanders colloquial present second-person singular"),
    ("loopt", "present singular third-person"),
    ("liep", "past singular third-person"),
    ("lopen", "plural present"),
    ("liepen", "past plural"),
    ("lope", "archaic present singular subjunctive"),
    ("loop", "imperative present singular"),
    ("lopend", "participle present"),
    ("gelopen", "participle past"),
]


class TableTests(SimpleTestCase):
    def test_a_strong_verb(self) -> None:
        table = build("lopen", LOPEN, "hebben/zijn", separable=False)
        assert table is not None
        self.assertEqual(
            [(r.person, r.present, r.past) for r in table.rows][:2], [("ik", "loop", "liep"), ("jij", "loopt", "liep")]
        )
        self.assertEqual(table.rows[3].present, "lopen")
        self.assertEqual(table.rows[2].perfect, "heeft / is gelopen")
        self.assertEqual(
            (table.past_participle, table.present_participle, table.imperative), ("gelopen", "lopend", "loop")
        )
        self.assertFalse(table.generated)

    def test_a_separable_verb_shows_both_clauses(self) -> None:
        forms = [
            ("bel op", "first-person main-clause present singular"),
            ("opbel", "first-person present singular subordinate-clause"),
            ("belde op", "first-person main-clause past singular"),
            ("opgebeld", "main-clause participle past"),
        ]
        table = build("opbellen", forms, "hebben", separable=True)
        assert table is not None
        self.assertEqual((table.rows[0].present, table.rows[0].subordinate), ("bel op", "dat ik opbel"))
        self.assertEqual(table.rows[0].perfect, "heb opgebeld")
        self.assertEqual(table.rows[3].present, "")  # never the infinitive in a separable verb's main clause

    def test_the_plural_present_falls_back_to_the_infinitive(self) -> None:
        table = build(
            "celebreren", [("celebreer", "indicative imperfect present singular first-person")], "", separable=False
        )
        assert table is not None
        self.assertEqual(table.rows[3].present, "celebreren")

    def test_no_perfect_is_guessed_without_an_auxiliary(self) -> None:
        table = build(
            "zijn", [("ben", "first-person present singular"), ("geweest", "past participle")], "", separable=False
        )
        assert table is not None
        self.assertEqual(table.rows[0].perfect, "")

    def test_no_table_without_a_present(self) -> None:
        self.assertIsNone(build("x", [("gex", "past participle")], "", separable=False))


class GeneratedTests(SimpleTestCase):
    def check(self, infinitive: str, ik: str, past: str, participle: str) -> None:
        table = generate(infinitive, "hebben")
        assert table is not None
        self.assertEqual((table.rows[0].present, table.rows[0].past, table.past_participle), (ik, past, participle))
        self.assertTrue(table.generated)

    def test_the_regular_pattern(self) -> None:
        self.check("werken", "werk", "werkte", "gewerkt")
        self.check("maken", "maak", "maakte", "gemaakt")
        self.check("bellen", "bel", "belde", "gebeld")
        self.check("leven", "leef", "leefde", "geleefd")  # the v counts for 't kofschip, not the f
        self.check("reizen", "reis", "reisde", "gereisd")
        self.check("azen", "aas", "aasde", "geaasd")  # a stem of two letters
        self.check("praten", "praat", "praatte", "gepraat")
        self.check("betalen", "betaal", "betaalde", "betaald")  # unstressed prefix: no ge-
        self.check("beven", "beef", "beefde", "gebeefd")  # be- here is no prefix

    def test_what_the_rules_dont_cover(self) -> None:
        self.assertIsNone(generate("zijn"))
        self.assertIsNone(generate("bel op"))
        table = generate("werken")
        assert table is not None
        self.assertEqual(table.rows[1].present, "werkt")
        self.assertEqual(table.rows[3].past, "werkten")
        self.assertEqual(table.rows[0].perfect, "")  # the auxiliary isn't known


class NormalizeTests(SimpleTestCase):
    def test_keys_fold_case_accents_and_stress(self) -> None:
        self.assertEqual(key("  Één  "), "een")
        self.assertEqual(key("ideeën"), "ideeen")
        self.assertEqual(key("молоко́"), "молоко")
        self.assertEqual(key("ёлка"), "елка")
        self.assertEqual(key("auto’s"), "auto's")

    def test_the_breve_stays(self) -> None:
        self.assertEqual(key("Йод"), "йод")

    def test_stress_and_script(self) -> None:
        self.assertEqual(strip_stress("ку́пленная"), "купленная")
        self.assertTrue(is_cyrillic("дом"))
        self.assertFalse(is_cyrillic("huis"))
