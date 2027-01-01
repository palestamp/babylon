"""The English build: words with their quotations and labels, spellings as forms, and what is left out."""

from django.test import SimpleTestCase

from lexicon.importer import english_wiktionary, gcide
from lexicon.models import Entry, Form, Gloss, Term

from .english_sources import DATABASE, EnglishCase


def entry(lemma: str, pos: str) -> Entry:
    return Entry.objects.using(DATABASE).get(lemma=lemma, pos=pos)


def words(**where: object) -> list[tuple[str, str]]:
    return list(Entry.objects.using(DATABASE).filter(**where).order_by("lemma", "pos").values_list("lemma", "pos"))


def meanings(lemma: str, pos: str, lang: str = "en") -> list[str]:
    return [g.text for g in entry(lemma, pos).glosses.filter(lang=lang).order_by("position")]


def forms_of(lemma: str, pos: str) -> set[str]:
    return set(entry(lemma, pos).forms.values_list("form", flat=True))


class EnglishImportTests(EnglishCase):
    def test_a_word_has_its_pronunciation_etymology_and_synonyms(self) -> None:
        word = entry("sanction", "noun")
        self.assertEqual(word.pronunciation, "/ˈseɪŋkʃən/")  # the American one
        self.assertEqual(word.etymology, "From Middle French sanction, from Latin sānctiō.")
        self.assertEqual(word.synonym_list, ["approval"])
        self.assertEqual(word.rank, 7)

    def test_meanings_carry_labels_and_quotations(self) -> None:
        approval, penalty = entry("sanction", "noun").glosses.filter(lang="en")
        self.assertEqual((approval.labels, penalty.labels), ("", "law"))
        quotes = list(approval.examples.order_by("position"))
        self.assertEqual([q.year for q in quotes], [1862, 1611, None])  # readable ones first, then made-up ones
        self.assertEqual(quotes[0].ref, "1862, Anthony Trollope")
        self.assertEqual(entry("trull", "noun").glosses.filter(lang="en")[0].labels, "archaic")

    def test_a_words_etymologies_are_one_entry(self) -> None:
        self.assertEqual(len(meanings("trull", "noun")), 2)
        self.assertEqual(entry("trull", "noun").etymology, "From Old French troller.\n\nFrom French tous les trois.")
        self.assertEqual(entry("trull", "noun").forms.count(), 1)

    def test_nested_definitions_keep_their_general_part(self) -> None:
        self.assertEqual(meanings("saw", "noun"), ["A tool with a toothed blade. — Such a tool with a fine blade."])

    def test_surnames_places_affixes_and_other_languages_are_left_out(self) -> None:
        self.assertEqual(words(lemma__in=["Faulkner", "-ness", "chose"]), [])
        self.assertEqual(meanings("Lethe", "name"), ["The river of forgetfulness in Hades."])

    def test_spellings_and_inflections_become_forms_of_their_word(self) -> None:
        self.assertIn("o'er", forms_of("over", "prep"))
        self.assertEqual(words(lemma="o'er"), [])
        self.assertIn("saw", forms_of("see", "verb"))
        # "fightin'" is a spelling of "fighting", which as a verb is only a form of "fight"
        self.assertIn("fightin'", forms_of("fighting", "noun"))
        self.assertEqual(words(lemma="fighting"), [("fighting", "noun")])
        self.assertIn("fighting", forms_of("fight", "verb"))

    def test_a_spelling_of_a_missing_word_does_not_join_one_spelt_nearly_so(self) -> None:
        self.assertNotIn("Banes", forms_of("bone", "noun"))  # "Bane" is not bone's dialect "bane"
        self.assertEqual(meanings("Banes", "noun"), ["plural of Bane"])

    def test_a_spelling_whose_word_is_missing_keeps_an_entry(self) -> None:
        self.assertEqual(meanings("NHS", "name"), ["Initialism of National Health Service."])
        self.assertFalse(Form.objects.using(DATABASE).filter(form="NHS").exists())

    def test_russian_comes_from_the_best_source_first(self) -> None:
        self.assertEqual(meanings("sanction", "noun", "ru"), ["санкция", "одобрение"])  # the word's own tables
        self.assertEqual(meanings("sanction", "verb", "ru"), ["санкционировать"])
        self.assertEqual(meanings("trull", "noun", "ru"), ["шлюха, потаскуха"])
        self.assertEqual(meanings("bone", "noun", "ru"), ["кость"])
        self.assertEqual(meanings("white", "adj", "ru"), ["белый"])

    def test_a_names_russian_stays_off_the_common_word(self) -> None:
        self.assertNotIn("английская фамилия", meanings("trull", "noun", "ru"))

    def test_russian_words_find_their_english_ones(self) -> None:
        found = set(Term.objects.using(DATABASE).filter(lang="ru", key="кость").values_list("entry__lemma", flat=True))
        self.assertEqual(found, {"bone"})
        self.assertFalse(Term.objects.using(DATABASE).filter(lang="en").exists())

    def test_a_spelling_does_not_lend_its_frequency(self) -> None:
        self.assertEqual(entry("see", "verb").rank, 2)  # "see", not its past "saw" further down the list
        self.assertEqual(entry("over", "prep").rank, 1)
        self.assertIsNone(entry("sea-green", "adj").rank)

    def test_the_report_and_a_rebuild(self) -> None:
        self.assertEqual(self.report.counts["quotations"], 6)
        self.assertEqual(self.report.counts["entries in Russian"], 5)
        self.assertEqual(Gloss.objects.using(DATABASE).count(), self.report.counts["meanings"])


class WebsterImportTests(EnglishCase):
    def notes(self, lemma: str, pos: str, kind: str) -> list[str]:
        return [n.text for n in entry(lemma, pos).notes.all() if n.kind == kind]

    def test_its_meanings_and_quotations_join_the_word(self) -> None:
        self.assertEqual(self.notes("sanction", "noun", "sense"), ["Solemn ratification; the act of a superior."])
        [note] = [n for n in entry("sanction", "noun").notes.all() if n.kind == "sense"]
        [quote] = note.examples.all()
        self.assertEqual((quote.text, quote.ref), ("“The strictest professors gave it their sanction.”", "Macaulay."))
        self.assertNotIn("Solemn ratification; the act of a superior.", meanings("sanction", "noun"))

    def test_synonym_lines_and_usage_notes(self) -> None:
        self.assertEqual(self.notes("sanction", "noun", "synonyms"), ["Ratification; authorization; countenance."])
        usage = "Sanction, Trull. Sanction is not the other."
        self.assertEqual(self.notes("sanction", "noun", "usage"), [usage])
        self.assertEqual(self.notes("trull", "noun", "usage"), [usage])  # on each word it tells apart
        # "bone" is no adjective here, as "fuliginous" is: the word gets the note all the same
        self.assertEqual(self.notes("bone", "noun", "usage"), ["Fuliginous, Bone. One is black."])

    def test_a_word_only_webster_has_gets_an_entry(self) -> None:
        self.assertEqual(entry("fuliginous", "adj").sources, "webster")
        self.assertEqual(meanings("fuliginous", "adj"), ["Pertaining to soot; dæmoné."])
        [gloss] = entry("fuliginous", "adj").glosses.all()
        self.assertEqual([q.ref for q in gloss.examples.all()], ["Shak."])

    def test_only_the_1913_text_is_read(self) -> None:
        self.assertNotIn("A thing from WordNet.", self.notes("sanction", "noun", "sense"))
        self.assertFalse(Entry.objects.using(DATABASE).filter(lemma__iexact="sanctioned").exists())


class GcideTests(SimpleTestCase):
    def test_a_usage_note_names_its_words(self) -> None:
        listed = " -- To <er>Abandon</er>, <er>Desert</er>. These differ."
        self.assertEqual(gcide.compared(listed), ["abandon", "desert"])
        essay = "<xex>Massacre</xex> denotes slaughter; <xex>butchery</xex> is crueler."
        self.assertEqual(gcide.compared(essay), ["massacre", "butchery"])

    def test_labels_and_characters(self) -> None:
        [item] = gcide.parse(
            "<p><ent>Kedge</ent> <pos>v. t.</pos> <fld>(Naut.)</fld> <def>To move a \\'94vessel<?/.</def>"
            " [<source>1913 Webster</source>]</p>"
        )
        self.assertEqual((item.pos, item.senses[0].label, item.senses[0].text), ("verb", "Naut.", "To move a vessel."))


class ParsingTests(EnglishCase):
    def test_a_quotations_year_is_read_from_its_source(self) -> None:
        [quote] = english_wiktionary.quotes({"examples": [{"text": "Þe boon.", "ref": "a1420, The British Museum"}]})
        self.assertEqual(quote.year, 1420)

    def test_an_etymology_tree_is_cut_off(self) -> None:
        text = "Etymology tree\nProto-Germanic *sagō\nEnglish saw\nFrom Middle English sawe."
        self.assertEqual(english_wiktionary.etymology(text), "From Middle English sawe.")
        self.assertEqual(english_wiktionary.etymology("Etymology tree\nEnglish saw"), "")

    def test_a_topic_inside_another_is_not_said_twice(self) -> None:
        self.assertEqual(english_wiktionary.labels({"topics": ["card-games", "games"]}), ["card games"])

    def test_a_long_thesaurus_page_is_no_synonym_list(self) -> None:
        self.assertEqual(entry("trull", "noun").synonym_list, ["tiers"])  # the short page's, not the 20 of the long one

    def test_broad_topics_say_nothing(self) -> None:
        found = english_wiktionary.labels({"tags": ["Southern-US", "countable"], "topics": ["sciences", "philosophy"]})
        self.assertEqual(found, ["Southern US", "philosophy"])
