"""Which article, plural and diminutive go to which meaning of a Dutch noun; the words are real."""

from django.test import SimpleTestCase

from lexicon.importer.nouns import MeaningFacts, MolexNoun, NounFacts, NounRecord, resolve


def record(
    article: str, plurals: str = "", diminutives: str = "", *, meanings: tuple[int, ...] = (0,), none: bool = False
) -> NounRecord:
    """`none`: said to have no plural or diminutive."""
    return NounRecord([(position, article) for position in meanings], plurals.split(), diminutives.split(), none, none)


def molex(articles: str, forms: str = "") -> MolexNoun:
    return MolexNoun(set(articles.split("/")), set(forms.split()))


class ResolveTests(SimpleTestCase):
    def articles(self, facts: NounFacts, count: int = 2) -> tuple[str, list[str]]:
        return facts.article, [facts.meanings.get(n, MeaningFacts()).article for n in range(count)]

    def test_an_ordinary_noun_keeps_everything_on_the_entry(self) -> None:
        facts = resolve([record("het", "huizen", "huisje", meanings=(0, 1))], [molex("het", "huizen")])
        self.assertEqual(facts, NounFacts("het", "huizen", "huisje", {}))

    def test_wiktionarys_two_words_stand_where_molex_has_one(self) -> None:
        # gracht: a canal (de), a grave (het)
        facts = resolve([record("de"), record("het", meanings=(1,))], [molex("de", "grachten")])
        self.assertEqual(self.articles(facts), ("de/het", ["de", "het"]))

    def test_molex_wins_where_wiktionary_agrees_with_itself(self) -> None:
        facts = resolve([record("de", "tarieven"), record("de", "tarieven", meanings=(1,))], [molex("het", "tarieven")])
        self.assertEqual(self.articles(facts), ("het", ["", ""]))

    def test_the_molex_word_with_the_same_plural_gives_the_article(self) -> None:
        words = [molex("de", "padden"), molex("het", "paden")]
        facts = resolve([record("", "paden"), record("de/het", "padden", meanings=(1,))], words)
        self.assertEqual(self.articles(facts), ("de/het", ["het", "de"]))

    def test_molexs_two_words_leave_wiktionarys_article_to_the_meaning_it_knows(self) -> None:
        facts = resolve([record("het", "woorden")], [molex("het", "woorden"), molex("de", "woorden")])
        self.assertEqual(self.articles(facts, 1), ("de/het", ["het"]))

    def test_one_molex_word_with_both_articles_takes_either(self) -> None:
        facts = resolve(
            [record("het", "ideeën"), record("de/het", "ideeën", meanings=(1,))], [molex("de/het", "ideeën")]
        )
        self.assertEqual(self.articles(facts), ("de/het", ["de/het", "de/het"]))

    def test_only_what_differs_leaves_the_entry(self) -> None:
        # bal: a ball, a dance
        facts = resolve([record("de", "ballen", "balletje"), record("het", "bals", "balletje", meanings=(1,))], [])
        self.assertEqual((facts.plural, facts.diminutive), ("", "balletje"))
        self.assertEqual(facts.meanings, {0: MeaningFacts("de", "ballen"), 1: MeaningFacts("het", "bals")})

    def test_a_meaning_without_a_plural_does_not_get_anothers(self) -> None:
        # vertrek: a departure, a room
        facts = resolve([record("het", "vertrekken", "vertrekje"), record("het", meanings=(1,), none=True)], [])
        self.assertEqual((facts.plural, facts.diminutive), ("", ""))
        self.assertEqual(facts.meanings, {0: MeaningFacts("", "vertrekken", "vertrekje")})

    def test_a_plural_not_given_is_no_difference(self) -> None:
        facts = resolve([record("het", "ideeën", "ideetje"), record("het", "ideeën", meanings=(1,))], [])
        self.assertEqual(facts, NounFacts("het", "ideeën", "ideetje", {}))

    def test_one_plural_in_common_is_no_difference(self) -> None:
        facts = resolve([record("de", "weiden weides"), record("de", "weides", meanings=(1,))], [])
        self.assertEqual((facts.plural, facts.meanings), ("weiden", {}))
