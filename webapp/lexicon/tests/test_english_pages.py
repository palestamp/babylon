"""The English search (spellings, guesses, Russian) and word page, and its volume beside the Dutch one."""

from django.contrib.auth.models import Permission, User
from django.urls import reverse

from lexicon.dictionaries import ENGLISH
from lexicon.models import Entry, Example, Gloss, SavedWord
from lexicon.services import words
from lexicon.services.quotations import seen_in
from lexicon.services.search import Found, Results, search

from .english_sources import DATABASE, EnglishCase

HOME = "/lexicon/english/"
SAVED = "/lexicon/english/saved/"


def url(lemma: str, pos: str, action: str = "word") -> str:
    return reverse(f"lexicon:{action}", args=["english", lemma, pos])


def find(query: str) -> Results:
    return search(ENGLISH, query)


def lemmas(found: list[Found]) -> list[str]:
    return [f.entry.lemma for f in found]


class EnglishSearchTests(EnglishCase):
    def test_a_word_and_its_forms(self) -> None:
        self.assertEqual(lemmas(find("Sanctioned").words), ["sanction"])
        self.assertEqual(lemmas(find("sanction").words), ["sanction", "sanction"])
        self.assertEqual(lemmas(find("sanction").from_english), [])

    def test_another_spelling_says_what_it_is(self) -> None:
        over, adjective = find("o’er").words  # a curly apostrophe, as books print it
        self.assertEqual((over.entry.lemma, over.via), ("over", "o'er: contraction, literary"))  # not "alternative"
        self.assertEqual(over.entry.pos, "prep")  # the part of speech the spelling has its own page for, first
        self.assertEqual(adjective.entry.pos, "adj")
        self.assertEqual({found.via for found in find("over").words}, {""})

    def test_a_results_line_does_not_repeat_itself(self) -> None:
        [adjective] = [found for found in find("over").words if found.entry.pos == "adj"]
        self.assertEqual(adjective.english, ["Finished. — Of a flower: wilting"])

    def test_the_lowercase_word_comes_first(self) -> None:
        self.assertEqual(lemmas(find("saw").words), ["saw", "Saw", "see"])

    def test_russian_finds_english(self) -> None:
        self.assertEqual(lemmas(find("кость").from_russian), ["bone"])

    def test_a_dropped_g_is_put_back(self) -> None:
        results = find("sanctionin'")
        self.assertFalse(results.found)
        assert results.guess
        self.assertEqual((results.guess.reading, lemmas(results.guess.words)), ("sanctioning", ["sanction"]))

    def test_a_compound_is_taken_apart(self) -> None:
        results = find("bonewhite")
        assert results.guess
        self.assertEqual(results.guess.reading, "bone + white")
        self.assertEqual(lemmas(results.guess.words), ["bone", "white"])

    def test_a_compound_written_with_a_hyphen_comes_first(self) -> None:
        results = find("seagreen")
        assert results.guess
        self.assertEqual((results.guess.reading, lemmas(results.guess.words)), ("sea-green", ["sea-green"]))

    def test_a_hyphen_says_where_to_take_it_apart(self) -> None:
        results = find("bone-white")
        assert results.guess
        self.assertEqual((results.guess.reading, lemmas(results.guess.words)), ("bone + white", ["bone", "white"]))

    def test_a_word_broken_at_a_line_end_is_joined(self) -> None:
        results = find("bo-ne")
        assert results.guess
        self.assertEqual((results.guess.reading, lemmas(results.guess.words)), ("bone", ["bone"]))

    def test_a_possessive_is_taken_off(self) -> None:
        for query, reading in (("trull's", "trull"), ("bonewhite’s", "bone + white")):
            with self.subTest(query=query):
                results = find(query)
                assert results.guess
                self.assertEqual(results.guess.reading, reading)

    def test_no_guess_for_a_word_that_is_found_or_hopeless(self) -> None:
        self.assertIsNone(find("bone").guess)
        self.assertIsNone(find("zzzzzzzz").guess)
        self.assertIsNone(find("zz-qq").guess)
        self.assertIsNone(find("bone-9").guess)

    def test_a_beginning_of_a_word(self) -> None:
        self.assertEqual(lemmas(find("sanct").near), ["sanction", "sanction"])


class EnglishPageTests(EnglishCase):
    def setUp(self) -> None:
        self.client.defaults["HTTP_HOST"] = "127.0.0.1"
        self.user = User.objects.create_user("reader", password="pw")
        self.user.user_permissions.add(Permission.objects.get(codename="open_lexicon"))
        self.client.force_login(self.user)

    def test_the_search_page_offers_a_guess(self) -> None:
        response = self.client.get(HOME, {"q": "bonewhite"})
        self.assertContains(response, "Maybe “bone + white”")
        self.assertContains(response, f'href="{url("bone", "noun")}?from=search"')

    def test_a_word_page(self) -> None:
        response = self.client.get(url("sanction", "noun"))
        self.assertContains(response, "/ˈseɪŋkʃən/")
        self.assertContains(response, "very common")
        self.assertContains(response, "<figcaption>1862, Anthony Trollope</figcaption>")
        self.assertContains(response, "2 more examples")
        self.assertContains(response, '<span class="lexicon-labels">law</span>')
        self.assertContains(response, "From Middle French sanction")
        self.assertContains(response, f'href="{HOME}?q=approval"')
        self.assertContains(response, "одобрение")
        self.assertContains(response, url("sanction", "verb"))

    def quoted(self, *lengths: int) -> words.Meaning:
        """A meaning with quotations of these lengths, of a word of its own."""
        lemma = f"quoted{sum(lengths)}"
        entry = Entry.objects.using(DATABASE).create(lemma=lemma, key=lemma, pos="noun")
        gloss = Gloss.objects.using(DATABASE).create(entry=entry, lang="en", text="x", position=0, source="t")
        Example.objects.using(DATABASE).bulk_create(
            Example(entry=entry, gloss=gloss, text="x" * length, position=n) for n, length in enumerate(lengths)
        )
        return words.detail(ENGLISH, self.user, lemma, "noun").meanings[0]

    def test_the_first_short_quotation_is_shown_and_long_ones_folded(self) -> None:
        for lengths, shown, folded in (((400, 90, 30), 90, [400, 30]), ((400, 300), None, [400, 300]), ((), None, [])):
            with self.subTest(lengths=lengths):
                meaning = self.quoted(*lengths)
                self.assertEqual(len(meaning.quote.text) if meaning.quote else None, shown)
                self.assertEqual([len(quote.text) for quote in meaning.more], folded)
        self.assertContains(self.client.get(url("quoted700", "noun")), "<summary>2 examples</summary>")

    def test_an_entry_of_many_meanings_folds_every_quotation(self) -> None:
        entry = Entry.objects.using(DATABASE).get(lemma="trull")
        page = url("trull", "noun")
        self.assertNotContains(self.client.get(page), "show all examples")
        for n in range(words.LONG_ENTRY):
            gloss = Gloss.objects.using(DATABASE).create(entry=entry, lang="en", text="x", position=9 + n, source="t")
            Example.objects.using(DATABASE).create(entry=entry, gloss=gloss, text="Short.", position=0)
        self.assertTrue(all(m.quote is None for m in words.detail(ENGLISH, self.user, "trull", "noun").meanings))
        response = self.client.get(page, {"from": "saved", "q": "a & b"})
        self.assertContains(response, f'href="{page}?from=saved&amp;q=a+%26+b&amp;examples=all">show all')
        response = self.client.get(page, {"examples": "all"})
        self.assertContains(response, f'href="{page}">fold the examples')
        self.assertContains(response, '<details class="lexicon-fold" open>', count=words.LONG_ENTRY + 1)

    def test_only_a_page_with_much_on_it_links_to_its_sections(self) -> None:
        self.assertEqual(words.detail(ENGLISH, self.user, "bone", "noun").links, [])
        self.assertNotContains(self.client.get(url("bone", "noun")), 'aria-label="sections"')
        page = self.client.get(url("sanction", "noun"))
        links = page.context["d"].links
        self.assertEqual([id for id, _ in links], ["russian", "synonyms", "usage", "webster", "etymology"])
        for id, _ in links:
            self.assertContains(page, f'href="#{id}"', count=1)
            self.assertContains(page, f'id="{id}"', count=1)

    def test_the_principal_parts_and_other_spellings(self) -> None:
        response = self.client.get(url("sanction", "verb"))
        self.assertContains(response, "past participle <strong>sanctioned</strong>")
        self.assertContains(self.client.get(url("over", "prep")), '<span lang="en">o&#x27;er</span>')

    def test_a_word_without_russian_says_so(self) -> None:
        response = self.client.get(url("see", "verb"))
        self.assertContains(response, "No Russian translation in the open sources.")
        self.assertNotContains(response, "translate into")  # no key for Google

    def test_websters_meanings_synonyms_and_usage(self) -> None:
        response = self.client.get(url("sanction", "noun"))
        self.assertContains(response, "Webster, 1913: 1 meaning")
        self.assertContains(response, "Ratification; authorization; countenance.")
        self.assertContains(response, "Sanction is not the other.")

    def test_a_word_only_webster_has(self) -> None:
        response = self.client.get(url("fuliginous", "adj"))
        self.assertContains(response, "From Webster’s dictionary of 1913.")
        self.assertContains(response, "Shak.")
        self.assertNotContains(response, "Webster, 1913:")

    def test_seen_in_quotations_given_for_other_words(self) -> None:
        response = self.client.get(url("trull", "noun"))
        self.assertContains(response, "The fighting <mark>trulls</mark> of the town.")  # its plural too
        self.assertContains(response, "quoted under")
        self.assertNotContains(response, "<mark>trull</mark> or other")  # its own quotation is above already

    def test_a_query_of_punctuation_in_a_word_is_safe(self) -> None:
        self.assertEqual(seen_in(DATABASE, "x", ['say "no"', "o'er", "-ness", "AND"]), [])

    def test_saved_words_are_a_volume_of_their_own(self) -> None:
        SavedWord.objects.create(user=self.user, dictionary="dutch", lemma="huis", pos="noun")
        self.client.post(url("trull", "noun", "save"), {"intent": "save"})
        response = self.client.get(SAVED)
        self.assertContains(response, "A female prostitute")
        self.assertNotContains(response, "huis")
        self.assertEqual(
            [(v.dictionary.name, v.count) for v in words.volumes(self.user)], [("Dutch", 1), ("English", 1)]
        )

    def test_the_header_has_both_dictionaries_and_the_app_reopens_the_last(self) -> None:
        response = self.client.get(HOME)
        for slug in ("dutch", "english"):
            self.assertContains(response, f'href="/lexicon/{slug}/"')
        self.assertRedirects(self.client.get(reverse("lexicon:index")), HOME, fetch_redirect_response=False)
