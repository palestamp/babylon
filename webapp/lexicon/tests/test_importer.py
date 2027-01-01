"""The import: each source fills what the ones before left out, and the result is what a learner needs."""

import tempfile
import zipfile
from pathlib import Path

from django.test import SimpleTestCase

from lexicon.importer import molex
from lexicon.importer.base import term_keys
from lexicon.importer.dutch import build
from lexicon.importer.wikdict import clean
from lexicon.importer.wiktionary import RussianTranslated, auxiliaries, gender_article, read_dutch, read_russian
from lexicon.models import Entry, Example, Form, Gloss, Language, Term

from .sources import DATABASE, MOLEX, WIKDICT, DutchCase, write_jsonl, write_molex, write_wikdict


def write_wikdict_again(path: Path, rows: list[tuple[str | None, str, str, float, int]]) -> None:
    path.unlink()
    write_wikdict(path, rows)


def entry(lemma: str, pos: str) -> Entry:
    return Entry.objects.using(DATABASE).get(lemma=lemma, pos=pos)


def glosses(lemma: str, pos: str, lang: str) -> list[str]:
    return list(Gloss.objects.using(DATABASE).filter(entry=entry(lemma, pos), lang=lang).values_list("text", flat=True))


class RulesTests(SimpleTestCase):
    def test_the_article_follows_the_gender(self) -> None:
        self.assertEqual(gender_article("n"), "het")
        self.assertEqual(gender_article("m"), "de")
        self.assertEqual(gender_article("f,m"), "de")
        self.assertEqual(gender_article("p"), "de")  # plural only: de hersenen
        self.assertEqual(gender_article("m,n"), "de/het")
        self.assertEqual(gender_article("m,f<q:rarely>"), "de")
        self.assertEqual(gender_article("?"), "")

    def test_the_meanings_decide_the_auxiliary_when_the_page_offers_both(self) -> None:
        both = {"hebben", "zijn"}
        self.assertEqual(auxiliaries(both, {"transitive"}), {"hebben"})  # ben opgebeld is the passive
        self.assertEqual(auxiliaries(both, {"ergative", "unergative"}), both)
        self.assertEqual(auxiliaries(both, {"ergative"}), {"zijn"})
        self.assertEqual(auxiliaries(both, set()), both)  # nothing to go by
        self.assertEqual(auxiliaries({"zijn"}, {"transitive"}), {"zijn"})  # one answer stays
        self.assertEqual(auxiliaries(set(), {"unergative"}), {"hebben"})

    def test_a_gloss_is_found_by_its_words(self) -> None:
        self.assertEqual(term_keys("to run, go fast (on foot)"), ["run", "go fast"])
        self.assertEqual(term_keys("a house, home; residence"), ["house", "home", "residence"])
        self.assertEqual(term_keys("the slot in the frame that accepts the axle"), [])  # a definition

    def test_translations_are_told_apart_by_their_language(self) -> None:
        def item(word: str, lang: str, **translations: str) -> dict[str, object]:
            found = [{"lang_code": code, "word": text} for code, text in translations.items()]
            senses = [{"glosses": ["a building"]}]
            return {"word": word, "lang_code": lang, "pos": "noun", "senses": senses, "translations": found}

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "words.jsonl.gz"
            write_jsonl(path, [item("huis", "nl", ru="дом", en="house", de="Haus")])
            [huis] = read_dutch(path)
            path.unlink()
            write_jsonl(path, [item("дом", "ru", nl="huis", en="house", de="Haus")])
            russian = list(read_russian(path, "nl"))
        self.assertEqual((huis.russian, huis.english), (["дом"], ["house"]))
        self.assertEqual(russian, [RussianTranslated("дом", "noun", ["huis"])])

    def test_wikdict_text_is_cleaned(self) -> None:
        self.assertEqual(clean("[[купленный|ку́пленная]] вещь"), "купленная вещь")
        self.assertEqual(clean("звонить (по телефону)"), "звонить")


class MolexTests(SimpleTestCase):
    def test_it_reads_articles_and_forms(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "molex.zip"
            write_molex(path, MOLEX)
            lemmas = {(item.lemma, item.pos): item for item in molex.read(path)}
        pad = lemmas["pad", "noun"]
        self.assertEqual(pad.article, "de/het")
        self.assertEqual(  # words only spelt alike stay apart
            [(sorted(noun.articles), sorted(noun.forms)) for noun in pad.nouns.values()],
            [(["de"], ["padden"]), (["de"], ["pads"]), (["het"], ["paden"])],
        )
        self.assertEqual(lemmas["fiets", "noun"].forms, {"fietsen": "NOU-C(number=pl)"})  # the form's own tag
        self.assertEqual(lemmas["fiets", "noun"].article, "de")
        self.assertEqual(lemmas["kaaimantaks", "noun"].article, "de")  # m/f
        self.assertIn("fietste", lemmas["fietsen", "verb"].forms)
        self.assertNotIn(("op", "noun"), lemmas)
        self.assertNotIn(("1 aprilmopje", "noun"), lemmas)

    def test_a_plain_zip_or_tsv_works_too(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "molex.zip"
            write_molex(path, MOLEX, nested=False)
            self.assertIn(("pad", "noun"), {(item.lemma, item.pos) for item in molex.read(path)})
            tsv = Path(folder) / "molex.tsv"
            tsv.write_text("l1\thuis\tNOU-C(gender=n,number=sg)\ta1\thuis\tNOU-C(number=sg)\n", encoding="utf-8")
            self.assertEqual(molex.read(tsv)[0].article, "het")

    def test_a_zip_without_a_tsv_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "empty.zip"
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("readme.txt", "nothing")
            with self.assertRaisesMessage(molex.MolexFormatError, "holds no .tsv file"):
                molex.read(path)

    def test_an_unexpected_layout_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "molex.zip"
            write_molex(path, [("just", "two")])
            with self.assertRaises(molex.MolexFormatError):
                molex.read(path)


def facts(lemma: str) -> list[tuple[str, str, str]]:
    """What each English meaning of a noun has of its own."""
    found = Gloss.objects.using(DATABASE).filter(entry=entry(lemma, "noun"), lang=Language.ENGLISH)
    return list(found.order_by("position").values_list("article", "plural", "diminutive"))


class BuildTests(DutchCase):
    def test_a_noun_has_its_article_plural_and_diminutive(self) -> None:
        huis = entry("huis", "noun")
        self.assertEqual((huis.article, huis.plural, huis.diminutive), ("het", "huizen", "huisje"))
        self.assertEqual(glosses("huis", "noun", Language.ENGLISH), ["a house, home; residence"])
        self.assertEqual(Example.objects.using(DATABASE).get(entry=huis).translation, "I live in a small house.")

    def test_molex_decides_the_article(self) -> None:
        self.assertEqual(entry("belastingtarief", "noun").article, "het")  # Wiktionary: de
        self.assertEqual(entry("fiets", "noun").article, "de")  # a word only Molex has
        self.assertIn("molex", entry("pad", "noun").sources)

    def test_molex_adds_only_nouns_that_are_no_known_word(self) -> None:
        self.assertEqual(entry("kaaimantaks", "noun").article, "de")
        added = set(Entry.objects.using(DATABASE).filter(sources="molex").values_list("lemma", "pos"))
        self.assertEqual(added, {("fiets", "noun"), ("kaaimantaks", "noun")})  # not fietsen (verb), liep, ME, n
        self.assertTrue(Form.objects.using(DATABASE).filter(entry=entry("pad", "noun"), form="paden").exists())

    def test_words_spelt_alike_make_one_entry_and_each_meaning_keeps_its_own(self) -> None:
        pad = entry("pad", "noun")
        self.assertEqual((pad.article, pad.plural, pad.diminutive), ("de/het", "", ""))
        path, toad, slot = facts("pad")
        self.assertEqual(path, ("het", "paden", "paadje"))
        self.assertEqual((toad, slot), (("de", "padden", "padje"),) * 2)
        self.assertEqual(self.report.counts["nouns that differ by meaning"], 1)

    def test_what_a_nouns_meanings_share_stays_on_the_entry(self) -> None:
        self.assertEqual(facts("huis"), [("", "", "")])
        deksel = entry("deksel", "noun")
        self.assertEqual((deksel.article, deksel.plural, deksel.diminutive), ("de/het", "deksels", "dekseltje"))
        self.assertEqual(facts("deksel"), [("de/het", "", "")])  # known to take either

    def test_a_verb_has_its_class_auxiliary_and_forms(self) -> None:
        lopen, opbellen = entry("lopen", "verb"), entry("opbellen", "verb")
        self.assertEqual((lopen.verb_class, lopen.auxiliary), ("strong", "hebben/zijn"))
        self.assertEqual((opbellen.verb_class, opbellen.auxiliary), ("separable weak", "hebben"))
        self.assertTrue(opbellen.separable)
        self.assertTrue(Form.objects.using(DATABASE).filter(entry=lopen, key="gelopen").exists())

    def test_a_form_with_an_entry_of_its_own_points_at_its_lemma(self) -> None:
        form = Form.objects.using(DATABASE).filter(key="liep", tags="past").get()
        self.assertEqual(form.entry.lemma, "lopen")
        self.assertFalse(Entry.objects.using(DATABASE).filter(lemma="liep").exists())

    def test_the_dutch_wiktionary_adds_entries_and_simple_forms(self) -> None:
        self.assertEqual(entry("tuinhuis", "noun").article, "het")
        celebreren = entry("celebreren", "verb")
        forms = set(Form.objects.using(DATABASE).filter(entry=celebreren).values_list("form", flat=True))
        self.assertEqual(forms, {"celebreer", "celebreert", "celebreerde", "gecelebreerd"})  # no "zal ...", no "ev."
        self.assertEqual(glosses("celebreren", "verb", Language.ENGLISH), ["celebrate"])

    def test_russian_comes_best_source_first_without_repeats_or_noise(self) -> None:
        self.assertEqual(glosses("huis", "noun", Language.RUSSIAN), ["дом, здание", "жилище"])
        self.assertEqual(glosses("pad", "noun", Language.RUSSIAN), ["тропа", "жаба"])  # no "пробздеться"
        self.assertEqual(glosses("gezellig", "adj", Language.RUSSIAN), ["уютный", "уютно"])

    def test_each_translation_keeps_the_best_evidence_for_it(self) -> None:
        def evidence(lemma: str, pos: str) -> list[tuple[str, str]]:
            found = Gloss.objects.using(DATABASE).filter(entry=entry(lemma, pos), lang=Language.RUSSIAN)
            return list(found.values_list("text", "evidence"))

        # a Russian word gave дом back too: the Russian Wiktionary's own meaning stays the evidence
        self.assertEqual(evidence("huis", "noun"), [("дом, здание", "direct"), ("жилище", "direct")])
        self.assertEqual(evidence("pad", "noun"), [("тропа", "direct"), ("жаба", "reverse")])
        self.assertEqual(evidence("gezellig", "adj"), [("уютный", "inferred"), ("уютно", "inferred")])
        self.assertEqual(self.report.counts["entries with only unsure Russian"], 1)

    def test_a_reverse_or_inferred_word_finds_below_a_direct_one(self) -> None:
        def weight(word: str, lemma: str) -> int:
            return Term.objects.using(DATABASE).get(lang=Language.RUSSIAN, key=word, entry__lemma=lemma).weight

        self.assertEqual((weight("жаба", "pad"), weight("уютный", "gezellig")), (0, 0))
        self.assertEqual(weight("тропа", "pad"), 2)
        self.assertEqual(weight("дом", "huis"), 3)  # direct, and a Russian word gives it back

    def test_a_guessed_english_translation_is_marked(self) -> None:
        rows = [("nld/tuinhuis__noun__1", "tuinhuis", "shed", 5.0, 0), (None, "tuinhuis", "summerhouse", 1.0, 1)]
        write_wikdict_again(self.sources.wikdict("nl-en"), WIKDICT["nl-en"] + rows)
        self.addCleanup(write_wikdict_again, self.sources.wikdict("nl-en"), WIKDICT["nl-en"])
        build(self.sources, molex_path=self.molex_path, say=lambda _: None)
        found = Gloss.objects.using(DATABASE).filter(entry=entry("tuinhuis", "noun"), lang=Language.ENGLISH)
        self.assertEqual(list(found.values_list("text", "evidence")), [("summerhouse", "direct"), ("shed", "inferred")])
        terms = Term.objects.using(DATABASE).filter(entry=entry("tuinhuis", "noun"), lang=Language.ENGLISH)
        self.assertEqual(dict(terms.values_list("key", "weight")), {"summerhouse": 1, "shed": 0})

    def test_english_and_russian_words_find_the_entry(self) -> None:
        terms = Term.objects.using(DATABASE)
        self.assertEqual(terms.get(lang=Language.ENGLISH, key="house", entry__lemma="huis").weight, 3)
        self.assertTrue(terms.filter(lang=Language.RUSSIAN, key="дом", entry__lemma="huis").exists())
        self.assertTrue(terms.filter(lang=Language.ENGLISH, key="path", entry__lemma="pad").exists())

    def test_entries_are_ranked_by_their_lemma_or_a_form(self) -> None:
        self.assertEqual(entry("huis", "noun").rank, 2)
        self.assertEqual(entry("lopen", "verb").rank, 3)  # by liep
        self.assertIsNone(entry("tuinhuis", "noun").rank)

    def test_affixes_are_left_out(self) -> None:
        self.assertFalse(Entry.objects.using(DATABASE).filter(lemma="-heid").exists())

    def test_building_again_replaces_everything(self) -> None:
        before = self.report.counts
        report = build(self.sources, molex_path=self.molex_path, say=lambda _: None)
        self.assertEqual(report.counts, before)
        self.assertEqual(Entry.objects.using(DATABASE).filter(lemma="huis", pos="noun").count(), 1)


class WithoutMolexTests(DutchCase):
    with_molex = False

    def test_wiktionary_alone_gives_both_articles_of_pad(self) -> None:
        self.assertEqual(entry("pad", "noun").article, "de/het")
        self.assertEqual([article for article, _, _ in facts("pad")], ["het", "de", "de"])
        self.assertEqual(entry("belastingtarief", "noun").article, "de")
        self.assertFalse(Entry.objects.using(DATABASE).filter(lemma="fiets").exists())
