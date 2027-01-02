import tempfile
from datetime import timedelta
from pathlib import Path

from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from playwright.sync_api import Dialog, expect

from lexicon.importer import english
from lexicon.importer.dutch import build
from lexicon.models import Entry, Example, Gloss, Lookup, Review, SavedWord, Term
from lexicon.services import memory
from lexicon.tests.english_sources import DATABASE as ENGLISH_DATABASE
from lexicon.tests.english_sources import write_sources as write_english_sources
from lexicon.tests.sources import DATABASE, write_sources
from webapp.harness import BrowserTestCase, browser_test


def assert_focus_is_an_underline(case: BrowserTestCase, dictionary: str) -> None:
    """The lookup box shows its focus, however it came, as a thicker line under it: no frame, and nothing moves."""
    page = case.page
    page.goto(case.url(reverse("lexicon:home", args=[dictionary])))
    box, button = page.locator("input[name=q]"), page.get_by_role("button", name="look up")
    style = """box => { const own = getComputedStyle(box); return [own.borderBottomWidth, own.outlineStyle, box.offsetHeight,
        box.clientHeight - parseFloat(own.paddingTop) - parseFloat(own.paddingBottom)]; }"""
    for colours in ("none", "active"):
        page.emulate_media(forced_colors=colours)
        expect(box).to_be_focused()
        on = box.evaluate(style)
        page.keyboard.press("Tab")
        expect(button).to_be_focused()
        case.assertEqual(button.evaluate("one => getComputedStyle(one).outlineStyle"), "solid")
        off = box.evaluate(style)
        case.assertEqual((on[:2], off[0], on[2:]), (["2px", "none"], "1px", off[2:]))
        box.click()
        case.assertEqual(box.evaluate(style), on)
        page.keyboard.press("Tab")
        page.keyboard.press("Shift+Tab")
        expect(box).to_be_focused()
        case.assertEqual(box.evaluate(style), on)


@browser_test
class TestLexicon(BrowserTestCase):
    databases = {"default", DATABASE}

    def setUp(self) -> None:
        super().setUp()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        build(write_sources(Path(folder.name)), molex_path=None, say=lambda _: None)

    def assert_fits_the_screen(self) -> None:
        overflow = self.page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
        self.assertLessEqual(overflow, 0)

    def test_typing_shows_results_and_a_word_can_be_saved(self) -> None:
        self.set_viewport("mobile")
        self.page.goto(self.url(reverse("lexicon:home", args=["dutch"])))
        box = self.page.locator("input[name=q]")
        expect(box).to_be_focused()
        size = self.page.evaluate("parseFloat(getComputedStyle(document.querySelector('input[name=q]')).fontSize)")
        self.assertGreaterEqual(size, 16)  # below 16px iOS zooms in on focus

        box.press_sequentially("liep")
        expect(self.page.locator("#lexicon-results")).to_contain_text("lopen")
        self.assertIn("q=liep", self.page.url)
        self.assert_fits_the_screen()

        box.fill("дом")
        expect(self.page.locator("#lexicon-results")).to_contain_text("Dutch for Russian")
        self.page.locator("#lexicon-results a", has_text="huis").click()

        expect(self.page.locator("h1")).to_contain_text("het huis")
        self.page.get_by_role("button", name="save", exact=True).click()
        expect(self.page.locator("#lexicon-save")).to_contain_text("saved ✓")
        expect(self.page.locator("#lexicon-save")).to_contain_text("first review tomorrow")
        self.page.get_by_text("add note", exact=True).click()
        note = self.page.get_by_label("Your note")
        self.assertGreaterEqual(float(note.evaluate("e => parseFloat(getComputedStyle(e).fontSize)")), 16)
        note.fill("the first word I learnt")
        self.page.get_by_role("button", name="keep note").click()
        expect(self.page.get_by_role("status")).to_have_text("note kept")
        self.assert_fits_the_screen()

        self.page.goto(self.url(reverse("lexicon:saved", args=["dutch"])))
        expect(self.page.locator(".lexicon-rows")).to_contain_text("huis")
        expect(self.page.locator(".lexicon-row-note")).to_have_text("the first word I learnt")
        expect(self.page.locator(".lexicon-volumes [aria-current=page]")).to_contain_text("Dutch 1")
        self.assert_fits_the_screen()
        self.assert_no_js_errors()

    def test_a_result_is_saved_and_forgotten_by_its_heart(self) -> None:
        self.set_viewport("mobile")
        entry = Entry.objects.using(DATABASE).get(lemma="huis", pos="noun")
        Term.objects.using(DATABASE).create(entry=entry, lang="en", key="huis", weight=1)  # listed twice
        self.page.goto(self.url(reverse("lexicon:home", args=["dutch"])))
        self.page.locator("input[name=q]").press_sequentially("huis")
        hearts = self.page.get_by_role("button", name="save huis (noun)")
        expect(hearts).to_have_count(2)
        for heart in hearts.all():
            box = heart.bounding_box()
            assert box is not None
            self.assertGreaterEqual(min(box["width"], box["height"]), 44)
        self.assert_accessible()
        self.assert_fits_the_screen()
        found = self.page.url

        hearts.last.click()
        for heart in hearts.all():
            expect(heart).to_have_attribute("aria-pressed", "true")
        expect(hearts.last).to_be_focused()
        expect(self.page).to_have_url(found)
        self.assertTrue(SavedWord.objects.filter(user=self.user, lemma="huis", pos="noun").exists())
        self.assert_accessible()

        self.page.keyboard.press("Enter")  # nothing to lose yet: not asked
        expect(hearts.first).to_have_attribute("aria-pressed", "false")
        expect(hearts.last).to_have_attribute("aria-pressed", "false")
        self.assertFalse(SavedWord.objects.exists())

        SavedWord.objects.create(user=self.user, dictionary="dutch", lemma="huis", pos="noun", note="keep me")
        self.page.reload()
        asked: list[str] = []

        def refuse(dialog: Dialog) -> None:
            asked.append(dialog.message)
            dialog.dismiss()

        self.page.on("dialog", refuse)
        self.wait_for_scripts()
        hearts.first.click()
        expect(hearts.first).to_have_attribute("aria-pressed", "true")
        self.assertEqual(asked, ["Forget this word and its note?"])
        self.assertEqual(SavedWord.objects.count(), 1)
        self.assert_no_js_errors()

    def test_a_word_saved_in_the_results_says_it_needs_a_note(self) -> None:
        self.set_viewport("mobile")
        Entry.objects.using(DATABASE).create(lemma="huisvesten", key="huisvesten", pos="verb")
        self.page.goto(self.url(reverse("lexicon:home", args=["dutch"])) + "?q=huisvesten")
        self.page.get_by_role("button", name="save huisvesten (verb)").click()
        said = self.page.get_by_text("needs a note to be reviewed")
        expect(said).to_be_visible()
        self.assert_accessible()
        self.assert_fits_the_screen()
        said.click(force=True)  # the row's link lies over it
        expect(self.page.get_by_label("Your note")).to_be_visible()
        self.assert_no_js_errors()

    def test_focus_in_the_lookup_box(self) -> None:
        assert_focus_is_an_underline(self, "dutch")

    def test_reviewing_the_words_due(self) -> None:
        self.set_viewport("mobile")
        for lemma, pos in (("huis", "noun"), ("lopen", "verb")):
            SavedWord.objects.create(
                user=self.user, dictionary="dutch", lemma=lemma, pos=pos, due_on=timezone.localdate()
            )
        self.page.goto(self.url(reverse("lexicon:home", args=["dutch"])))
        due = self.page.locator("#lexicon-due")
        expect(due).to_have_text("2")
        self.page.get_by_role("link", name="2 words to review").click()

        card = self.page.locator("#lexicon-review")
        word = card.locator("> p.lexicon-card-word")
        expect(card).to_contain_text("2 words left")
        expect(word).to_contain_text("huis")
        forgot = self.page.get_by_role("button", name="forgot again today")
        expect(forgot).to_be_hidden()  # no answering before looking
        expect(card.locator(".lexicon-article")).to_be_hidden()
        self.assert_fits_the_screen()

        self.page.get_by_text("show answer").click()
        expect(card.locator(".lexicon-article")).to_have_text("het")
        expect(card).to_contain_text("a house")
        self.assert_accessible()
        for button in card.get_by_role("button").all():
            box = button.bounding_box()
            assert box is not None
            self.assertGreaterEqual(box["height"], 44)
        self.assert_fits_the_screen()
        forgot.click()

        expect(word).to_contain_text("lopen")
        expect(card).to_contain_text("2 words left")
        self.page.get_by_text("show answer").click()
        self.page.get_by_role("button", name="knew it").click()

        expect(card).to_contain_text("1 word left")
        expect(due).to_have_text("1")
        expect(word).to_contain_text("huis")  # forgotten: back after the others
        self.page.get_by_text("show answer").click()
        self.page.get_by_role("button", name="knew it").click()

        expect(card).to_contain_text("Nothing left to review today")
        expect(due).to_have_text("")
        self.assert_fits_the_screen()
        self.assert_no_js_errors()

    def test_a_review_by_keyboard(self) -> None:
        words = [
            SavedWord.objects.create(
                user=self.user, dictionary="dutch", lemma=lemma, pos=pos, due_on=timezone.localdate()
            )
            for lemma, pos in (("huis", "noun"), ("lopen", "verb"))
        ]
        self.page.goto(self.url(reverse("lexicon:review", args=["dutch"])))
        show = self.page.locator("#lexicon-review summary")
        outcome = self.page.locator("#lexicon-outcome")
        forgot = self.page.get_by_role("button", name="forgot")
        knew = self.page.get_by_role("button", name="knew it")
        expect(show).not_to_be_focused()  # opening the page moves nothing
        expect(show).to_have_accessible_description("huis noun 2 words left")
        show.focus()

        def reveal() -> None:
            expect(show).to_be_focused()
            self.page.keyboard.press("Enter")
            expect(forgot).to_be_visible()
            self.page.keyboard.press("Tab")  # the full entry
            self.page.keyboard.press("Tab")
            expect(forgot).to_be_focused()

        top = show.bounding_box()
        reveal()
        self.page.keyboard.press("Enter")
        expect(outcome).to_have_text("huis: again today.")
        assert top is not None
        after = show.bounding_box()
        assert after is not None
        self.assertAlmostEqual(after["y"], top["y"], delta=1)  # the card didn't jump

        reveal()
        self.page.keyboard.press("Tab")
        expect(knew).to_be_focused()
        self.page.route("**/review/*/", lambda route: route.fulfill(status=503, body="Busy."))
        self.page.keyboard.press("Enter")
        expect(self.page.locator("#request-error")).to_contain_text("Busy.")
        expect(knew).to_be_focused()  # to try again
        self.page.unroute("**/review/*/")
        self.page.keyboard.press("Enter")
        expect(outcome).to_have_text("lopen: back in 2 days.")

        reveal()
        self.page.keyboard.press("Enter")
        expect(outcome).to_have_text("Last word, try once more.")
        reveal()
        self.page.keyboard.press("Tab")
        self.page.keyboard.press("Enter")
        expect(outcome).to_have_text("huis: back in 1 day.")
        expect(self.page.locator("#lexicon-finished")).to_be_focused()
        self.assertEqual(Review.objects.filter(word__in=words).count(), 4)

    def test_an_answer_leaves_focus_that_is_elsewhere(self) -> None:
        word = SavedWord.objects.create(
            user=self.user, dictionary="dutch", lemma="huis", pos="noun", due_on=timezone.localdate()
        )
        self.page.goto(self.url(reverse("lexicon:review", args=["dutch"])))
        self.page.get_by_text("show answer").click()
        word.due_on += timedelta(days=3)  # answered on another device
        word.save()
        self.page.evaluate(
            """() => {
                const link = document.querySelector("main a");
                document.addEventListener("htmx:beforeRequest", () => link.focus());
                link.id = "elsewhere";
            }"""
        )
        self.page.get_by_role("button", name="knew it").click()
        expect(self.page.locator("#lexicon-outcome")).to_contain_text("Nothing recorded")
        expect(self.page.locator("#elsewhere")).to_be_focused()

    def test_the_stats_of_many_reviews_fit_a_phone(self) -> None:
        now, today = timezone.now(), timezone.localdate()
        for n in range(150):
            entry = Entry.objects.using(DATABASE).create(
                lemma=f"woordenboek{n}", key=f"woordenboek{n}", pos="noun", article="het"
            )
            stability, ago = 1.5 ** (n % 14), n * 7 % 13
            word = SavedWord.objects.create(
                user=self.user,
                dictionary="dutch",
                lemma=entry.lemma,
                pos="noun",
                stability=stability,
                difficulty=5,
                reviewed_at=now - timedelta(days=ago),
                due_on=today + timedelta(days=memory.interval(memory.Memory(stability, 5)) - ago),
            )
            for days, knew in ((ago + 50, n % 3 > 0), (ago + 9, n % 8 > 0), (ago, n % 9 > 0)):
                Review.objects.create(word=word, answered_at=now - timedelta(days=days), knew=knew)
        for viewport in ("mobile", "desktop"):
            with self.subTest(viewport=viewport):
                self.set_viewport(viewport)
                self.page.goto(self.url(reverse("lexicon:review", args=["dutch"])))
                self.page.get_by_role("link", name="stats", exact=True).click()
                expect(self.page.locator("h1")).to_have_text("Dutch stats")
                expect(self.page.locator(".lexicon-bars li")).to_have_count(28)
                expect(self.page.locator(".lexicon-rows .lexicon-row")).to_have_count(10)
                self.assert_fits_the_screen()
        self.assert_no_js_errors()

    def test_forgetting_a_word_with_a_note_asks_first(self) -> None:
        self.set_viewport("mobile")
        self.page.goto(self.url(reverse("lexicon:word", args=["dutch", "huis", "noun"])))
        self.page.get_by_role("button", name="save", exact=True).click()
        self.page.get_by_text("add note", exact=True).click()
        self.page.get_by_label("Your note").fill("keep me")
        self.page.get_by_role("button", name="keep note").click()
        expect(self.page.get_by_role("status")).to_have_text("note kept")

        asked: list[str] = []

        def refuse(dialog: Dialog) -> None:
            asked.append(dialog.message)
            dialog.dismiss()

        self.page.on("dialog", refuse)
        self.page.get_by_text("manage", exact=True).click()
        self.page.get_by_role("button", name="forget").click()
        expect(self.page.get_by_label("Your note")).to_have_value("keep me")
        self.assertEqual(asked, ["Forget this word and its note?"])

    def test_a_review_is_paused_and_resumed(self) -> None:
        self.set_viewport("mobile")
        SavedWord.objects.create(
            user=self.user, dictionary="dutch", lemma="huis", pos="noun", due_on=timezone.localdate()
        )
        self.page.goto(self.url(reverse("lexicon:word", args=["dutch", "huis", "noun"])))
        due = self.page.locator("#lexicon-due")
        expect(due).to_have_text("1")
        self.page.get_by_text("manage", exact=True).click()
        self.page.get_by_role("button", name="pause review").click()
        expect(self.page.locator("#lexicon-save")).to_contain_text("review paused")
        expect(due).to_have_text("")
        self.assert_accessible()
        self.assert_fits_the_screen()
        self.page.get_by_role("button", name="resume review").click()
        expect(self.page.locator("#lexicon-save")).to_contain_text("first review today")
        expect(due).to_have_text("1")
        self.assert_no_js_errors()

    def test_only_a_word_clicked_in_the_results_is_looked_up_lately(self) -> None:
        self.set_viewport("mobile")
        self.page.goto(self.url(reverse("lexicon:home", args=["dutch"])))
        box = self.page.locator("input[name=q]")
        box.fill("groot")  # found, never opened
        expect(self.page.locator("#lexicon-results")).to_contain_text("big")
        box.fill("huis")
        self.page.locator("#lexicon-results a", has_text="huis").first.click()
        expect(self.page.locator("h1")).to_contain_text("het huis")

        self.page.goto(self.url(reverse("lexicon:home", args=["dutch"])))
        expect(self.page.locator(".lexicon-recent li")).to_have_text(["huis"])
        self.page.locator(".lexicon-recent a").click()
        expect(self.page.locator("h1")).to_contain_text("het huis")
        self.assert_no_js_errors()

    def test_a_lookup_is_one_step_of_history(self) -> None:
        self.set_viewport("mobile")
        Lookup.objects.create(user=self.user, dictionary="dutch", lemma="huis", pos="noun", looked_up_at=timezone.now())
        self.page.goto(self.url(reverse("lexicon:saved", args=["dutch"])))
        home = self.url(reverse("lexicon:home", args=["dutch"]))
        self.page.goto(home)
        box = self.page.locator("input[name=q]")
        results = self.page.locator("#lexicon-results")
        idle = self.page.locator("#lexicon-idle")
        expect(idle).to_be_visible()

        box.press_sequentially("li")
        expect(results).to_contain_text("Nothing found for “li”")
        expect(idle).to_be_hidden()
        box.press_sequentially("ep")
        expect(results).to_contain_text("liep · past singular of lopen")
        expect(self.page).to_have_url(f"{home}?q=liep")
        box.fill("")
        expect(results).to_have_text("")
        expect(idle).to_be_visible()
        expect(box).to_be_focused()

        box.fill("liep")
        expect(results).to_contain_text("lopen")
        self.page.reload()
        expect(box).to_have_value("liep")
        expect(idle).to_be_hidden()
        results.get_by_role("link", name="lopen").click()
        expect(self.page.locator("h1")).to_contain_text("lopen")
        self.page.go_back()
        expect(box).to_have_value("liep")
        expect(results).to_contain_text("past singular of lopen")
        expect(self.page.locator(".lexicon")).to_have_count(1)  # the page, not the results alone

        box.press("End")
        box.press_sequentially("en")
        box.press("Enter")
        expect(self.page).to_have_url(f"{home}?q=liepen")
        expect(results).to_contain_text("past plural of lopen")
        self.page.go_back()
        expect(self.page.locator("h1")).to_have_text("Saved words")  # no half-word on the way
        self.assert_no_js_errors()

    def test_a_row_is_one_link(self) -> None:
        self.set_viewport("mobile")
        long = "arbeidsongeschiktheidsverzekeringsmaatschappij"
        Entry.objects.using(DATABASE).create(lemma=long, key=long, pos="noun", article="de")
        for lemma in ("huis", long):
            SavedWord.objects.create(user=self.user, dictionary="dutch", lemma=lemma, pos="noun")
        self.page.goto(self.url(reverse("lexicon:saved", args=["dutch"])))
        self.assert_accessible()
        self.assert_fits_the_screen()

        row = self.page.locator(".lexicon-row", has_text="a house")
        link = row.get_by_role("link")
        self.assertEqual(link.get_attribute("aria-describedby"), f"lexicon-saved-{self.saved_pk('huis')}")
        link.focus()
        self.page.keyboard.press("Shift+Tab")
        self.page.keyboard.press("Tab")
        outline = link.evaluate("a => getComputedStyle(a, '::after').outlineStyle")
        self.assertEqual(outline, "solid")

        # the far end of the row is still the word; only one the dictionary lacks has a button
        expect(self.page.get_by_role("button", name="forget")).to_have_count(0)
        box = row.bounding_box()
        assert box is not None
        self.page.mouse.click(box["x"] + box["width"] - 5, box["y"] + box["height"] / 2)
        expect(self.page.locator("h1")).to_contain_text("het huis")

        self.page.go_back()
        self.page.locator(".lexicon-row .lexicon-meaning", has_text="a house").click(force=True)
        expect(self.page.locator("h1")).to_contain_text("het huis")
        self.assert_no_js_errors()

    def test_an_older_saved_word_is_found_and_left_where_it_was(self) -> None:
        self.set_viewport("mobile")
        SavedWord.objects.create(user=self.user, dictionary="dutch", lemma="huis", pos="noun", note="aan de gracht")
        for n in range(35):
            Entry.objects.using(DATABASE).create(lemma=f"woord{n}", key=f"woord{n}", pos="noun", article="het")
            SavedWord.objects.create(user=self.user, dictionary="dutch", lemma=f"woord{n}", pos="noun")
        SavedWord.objects.create(user=self.user, dictionary="dutch", lemma="gone", pos="noun")
        self.page.goto(self.url(reverse("lexicon:saved", args=["dutch"])))
        self.assert_accessible()
        self.assert_fits_the_screen()
        for link in self.page.locator(".lexicon-shows a, .lexicon-pages a").all():
            box = link.bounding_box()
            assert box is not None
            self.assertGreaterEqual(box["height"], 44)

        self.page.get_by_role("link", name="older").click()
        expect(self.page.locator(".lexicon-pages")).to_contain_text("page 2 of 2")
        self.page.get_by_role("link", name="huis").click()
        self.page.get_by_role("link", name="saved words").click()
        expect(self.page.locator(".lexicon-pages")).to_contain_text("page 2 of 2")

        self.page.get_by_label("Find a saved word").fill("Gracht")
        self.page.keyboard.press("Enter")
        expect(self.page.locator(".lexicon-row")).to_have_count(1)
        expect(self.page.locator(".lexicon-shows")).to_contain_text("1 of 37")
        self.page.get_by_role("link", name="with notes").click()
        expect(self.page.get_by_label("Find a saved word")).to_have_value("Gracht")
        self.page.locator(".lexicon-row-note").click(force=True)
        expect(self.page.locator("h1")).to_contain_text("het huis")
        self.assert_accessible()
        self.assert_no_js_errors()

    def saved_pk(self, lemma: str) -> int:
        return SavedWord.objects.get(lemma=lemma).pk

    def test_results_and_recent_links_are_easy_to_touch(self) -> None:
        self.set_viewport("mobile")
        for pos in ("noun", "verb"):
            Entry.objects.using(DATABASE).get_or_create(lemma="huizen", pos=pos, defaults={"key": "huizen"})
            Lookup.objects.create(
                user=self.user, dictionary="dutch", lemma="huizen", pos=pos, looked_up_at=timezone.now()
            )
        self.page.goto(self.url(reverse("lexicon:home", args=["dutch"])))
        recent = self.page.locator(".lexicon-recent a")
        expect(recent).to_have_text(["huizen verb", "huizen noun"])
        box = recent.first.bounding_box()
        assert box is not None
        self.assertGreaterEqual(box["height"], 44)
        self.assert_accessible()

        self.page.locator("input[name=q]").fill("дом")
        meaning = self.page.locator("#lexicon-results .lexicon-meaning[lang=ru]").first
        expect(meaning).to_be_visible()
        self.assert_accessible()
        meaning.click(force=True)
        expect(self.page.locator("h1")).to_contain_text("het huis")
        self.assert_no_js_errors()

    def test_unsure_translations_are_folded_behind_the_sure_ones(self) -> None:
        self.set_viewport("mobile")
        self.page.goto(self.url(reverse("lexicon:word", args=["dutch", "pad", "noun"])))
        expect(self.page.locator(".lexicon-noun-facts")).to_have_count(3)
        expect(self.page.locator(".lexicon-noun-facts").first).to_be_visible()
        toad = self.page.get_by_text("жаба")
        expect(toad).to_be_hidden()
        self.page.get_by_text("Unsure translations").click()
        expect(toad).to_be_visible()
        self.page.goto(self.url(reverse("lexicon:word", args=["dutch", "gezellig", "adj"])))
        expect(self.page.get_by_text("уютный")).to_be_visible()
        self.assert_accessible()
        self.assert_fits_the_screen()
        self.assert_no_js_errors()

    def test_a_note_half_written_survives_a_failure_and_a_pause(self) -> None:
        SavedWord.objects.create(user=self.user, dictionary="dutch", lemma="huis", pos="noun", note="aan de gracht")
        self.page.goto(self.url(reverse("lexicon:word", args=["dutch", "huis", "noun"])))
        note, editor = self.page.locator("#lexicon-note .lexicon-row-note"), self.page.get_by_label("Your note")
        expect(note).to_have_text("aan de gracht")
        expect(editor).to_be_hidden()
        self.page.get_by_text("edit note", exact=True).click()
        expect(note).to_be_hidden()
        editor.fill("a draft")
        self.page.get_by_text("manage", exact=True).click()
        self.page.get_by_role("button", name="pause review").click()
        expect(self.page.locator("#lexicon-save")).to_contain_text("review paused")
        expect(editor).to_have_value("a draft")

        self.page.route("**/note/", lambda route: route.fulfill(status=503, body="Busy."))
        self.page.get_by_role("button", name="keep note").click()
        expect(self.page.locator("#request-error")).to_contain_text("Busy.")
        expect(editor).to_have_value("a draft")
        self.page.unroute("**/note/")
        self.page.get_by_role("button", name="keep note").click()
        expect(note).to_have_text("a draft")
        expect(editor).to_be_hidden()
        self.assert_accessible()

    def test_a_conjugation_scrolls_with_its_persons_in_view(self) -> None:
        for width in (320, 390, 1280):
            with self.subTest(width=width):
                self.page.set_viewport_size({"width": width, "height": 800})
                self.page.goto(self.url(reverse("lexicon:word", args=["dutch", "opbellen", "verb"])))
                table = self.page.get_by_role("region", name="Conjugation")
                expect(table.locator("thead th").first).to_have_text("person")
                self.assert_fits_the_screen()
                self.assert_accessible()
                person, last = table.get_by_text("wij / jullie / zij"), table.get_by_text("dat wij opbellen")
                table.evaluate("e => e.scrollLeft = e.scrollWidth")
                box, name, cell = table.bounding_box(), person.bounding_box(), last.bounding_box()
                assert box and name and cell
                self.assertAlmostEqual(name["x"], box["x"], delta=1)
                self.assertGreaterEqual(cell["x"], name["x"] + name["width"])  # beside the person, not under it
                self.assertLessEqual(cell["x"] + cell["width"], box["x"] + box["width"] + 1)
                if width == 320:
                    self.assertGreater(table.evaluate("e => e.scrollLeft"), 0)
                    table.evaluate("e => e.scrollLeft = 0")
                    table.focus()
                    self.page.keyboard.press("ArrowRight")
                    self.page.wait_for_function("document.querySelector('.lexicon-table-wrap').scrollLeft > 0")
        self.assert_no_js_errors()

    def test_the_bars_of_the_stats_have_room(self) -> None:
        now = timezone.localtime()  # a day back is one on the calendar, also over a change of the clock
        entry = Entry.objects.using(DATABASE).create(lemma="woord", key="woord", pos="noun", article="het")
        word = SavedWord.objects.create(user=self.user, dictionary="dutch", lemma=entry.lemma, pos="noun")
        Review.objects.bulk_create(
            Review(word=word, answered_at=now - timedelta(days=days), knew=True) for days in range(1500)
        )
        for width in (320, 390, 1280):
            with self.subTest(width=width):
                self.page.set_viewport_size({"width": width, "height": 800})
                self.page.goto(self.url(reverse("lexicon:stats", args=["dutch"])))
                expect(self.page.locator(".lexicon-shares").first).to_contain_text("1499 of 1499")
                self.assert_fits_the_screen()
                for row in self.page.locator(".lexicon-shares li").all():
                    whole = row.bounding_box()
                    bar = row.locator(".lexicon-share").bounding_box()
                    number = row.locator(".lexicon-share-number").bounding_box()
                    assert whole and bar and number
                    self.assertGreaterEqual(bar["width"], 100)
                    if width < 480:
                        self.assertAlmostEqual(bar["width"], whole["width"], delta=1)
                    self.assertLessEqual(number["x"] + number["width"], whole["x"] + whole["width"] + 1)
                for tab in self.page.locator(".site-nav .nav-link:visible").all():
                    box = tab.bounding_box()
                    assert box is not None
                    self.assertLessEqual(box["x"] + box["width"], width)
        self.assert_no_js_errors()

    def test_the_credits_sit_at_the_foot_of_the_screen(self) -> None:
        self.set_viewport("mobile")
        self.page.goto(self.url(reverse("lexicon:home", args=["dutch"])))

        credits_box = self.page.locator("footer .lexicon-credits").bounding_box()
        assert credits_box is not None and self.page.viewport_size is not None
        self.assertAlmostEqual(credits_box["y"] + credits_box["height"], self.page.viewport_size["height"], delta=1)
        self.assert_fits_the_screen()
        self.assert_no_js_errors()

    def test_a_second_tab_neither_forgets_nor_overwrites(self) -> None:
        url = self.url(reverse("lexicon:word", args=["dutch", "huis", "noun"]))
        self.page.goto(url)
        context = self.browser.new_context(storage_state=self.page.context.storage_state())  # the second tab
        self.addCleanup(context.close)
        other = context.new_page()
        other.goto(url)
        self.page.get_by_role("button", name="save", exact=True).click()
        self.page.get_by_text("add note", exact=True).click()
        self.page.get_by_label("Your note").fill("from the first tab")
        self.page.get_by_role("button", name="keep note").click()
        expect(self.page.get_by_role("status")).to_have_text("note kept")

        other.get_by_role("button", name="save", exact=True).click()  # it still shows the word as not saved
        expect(other.get_by_label("Your note")).to_have_value("from the first tab")

        other.get_by_text("edit note", exact=True).click()
        other.get_by_label("Your note").fill("from the second tab")
        expect(other.get_by_role("status")).to_have_count(0)
        other.get_by_role("button", name="keep note").click()
        expect(other.get_by_role("status")).to_have_text("note kept")
        self.page.get_by_text("edit note", exact=True).click()
        self.page.get_by_label("Your note").fill("the first tab's draft")
        self.page.get_by_role("button", name="keep note").click()
        expect(self.page.get_by_role("alert").first).to_contain_text("from the second tab")
        expect(self.page.get_by_label("Your note")).to_have_value("the first tab's draft")


@browser_test
@override_settings(FEEDBACK_GITHUB_TOKEN="ghp_test_token")
class TestLexiconFeedback(BrowserTestCase):
    databases = {"default", DATABASE}

    def test_the_box_sits_bottom_right_thumb_sized_and_covers_nothing(self) -> None:
        self.set_viewport("mobile")
        self.page.goto(self.url(reverse("lexicon:home", args=["dutch"])))

        toggle = self.page.locator(".feedback-toggle")
        box = toggle.bounding_box()
        assert box is not None
        self.assertGreaterEqual(box["height"], 44)
        width = self.page.evaluate("window.innerWidth")
        height = self.page.evaluate("window.innerHeight")
        self.assertGreater(box["x"], width / 2)  # the right half
        self.assertGreater(box["y"], height / 2)  # the bottom half
        self.page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
        # where the credits' text ends: their padding is the room left for the box
        page_end = self.page.evaluate(
            "(() => { const p = document.querySelector('.lexicon-credits');"
            " return p.getBoundingClientRect().bottom - parseFloat(getComputedStyle(p).paddingBottom); })()"
        )
        top = toggle.bounding_box()
        assert top is not None
        self.assertLessEqual(page_end, top["y"])

        toggle.click()
        font = self.page.evaluate("getComputedStyle(document.querySelector('#feedback-message')).fontSize")
        self.assertEqual(font, "16px")
        self.assert_no_js_errors()


@browser_test
class TestEnglish(BrowserTestCase):
    databases = {"default", ENGLISH_DATABASE}

    def setUp(self) -> None:
        super().setUp()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        english.build(write_english_sources(Path(folder.name)), say=lambda _: None)

    def test_focus_in_the_lookup_box(self) -> None:
        assert_focus_is_an_underline(self, "english")
        box = self.page.locator("input[name=q]")
        box.press_sequentially("sanction")
        expect(self.page.locator("#lexicon-results")).to_contain_text("sanction")
        expect(box).to_be_focused()
        box.press("Enter")
        self.page.wait_for_url("**/?q=sanction")
        expect(self.page.locator("#lexicon-results")).to_contain_text("sanction")

    def test_a_guessed_word_opens_with_its_quotations(self) -> None:
        self.set_viewport("mobile")
        self.page.goto(self.url(reverse("lexicon:home", args=["english"])))
        self.page.locator("input[name=q]").press_sequentially("sanctionin'")
        results = self.page.locator("#lexicon-results")
        expect(results).to_contain_text("Maybe “sanctioning”")
        results.locator("a", has_text="sanction").click()  # the verb: only it has "sanctioning"
        expect(self.page.locator("h1")).to_have_text("sanction")
        self.page.get_by_role("link", name="sanction (noun)").click()

        expect(self.page.locator(".lexicon-quote figcaption").first).to_be_visible()
        fold = self.page.locator("details.lexicon-fold").first
        expect(fold.locator("figure").first).to_be_hidden()
        fold.locator("summary").click()
        expect(fold.locator("figure").first).to_be_visible()
        webster = self.page.locator("details", has_text="Webster, 1913:")
        webster.locator("summary").click()
        expect(webster).to_contain_text("Solemn ratification")
        self.assert_fits()

    def test_a_long_entry_starts_with_its_meanings(self) -> None:
        self.set_viewport("mobile")
        run = Entry.objects.using(ENGLISH_DATABASE).create(lemma="run", key="run", pos="verb")
        for n in range(12):
            gloss = Gloss.objects.using(ENGLISH_DATABASE).create(
                entry=run, lang="en", text=f"To move, sense {n}.", position=n, source="t"
            )
            Example.objects.using(ENGLISH_DATABASE).create(entry=run, gloss=gloss, text="He ran. " * 40, position=0)
        Gloss.objects.using(ENGLISH_DATABASE).create(entry=run, lang="ru", text="бежать", position=0, source="t")
        self.page.goto(self.url(reverse("lexicon:word", args=["english", "run", "verb"])))
        expect(self.page.locator(".lexicon-senses figure").first).to_be_hidden()
        self.page.get_by_role("navigation", name="sections").get_by_role("link", name="Russian").click()
        expect(self.page.get_by_text("бежать")).to_be_in_viewport()
        self.page.get_by_role("link", name="show all examples").click()
        expect(self.page.locator(".lexicon-senses figure").last).to_be_visible()
        self.assert_accessible()
        self.page.get_by_role("link", name="fold the examples").click()
        expect(self.page.locator(".lexicon-senses figure").first).to_be_hidden()
        self.assert_fits()

    def test_one_meaning_is_chosen_to_review(self) -> None:
        self.set_viewport("mobile")
        self.page.goto(self.url(reverse("lexicon:word", args=["english", "sanction", "noun"])))
        approval = self.page.get_by_role("button", name="review this meaning: An approval")
        penalty = self.page.get_by_role("button", name="review this meaning: A penalty")
        penalty.click()
        expect(penalty).to_have_attribute("aria-pressed", "true")
        expect(penalty).to_be_focused()
        saved = self.page.locator("#lexicon-save")
        expect(saved).to_contain_text("one meaning chosen")
        self.page.get_by_text("add note", exact=True).click()
        self.page.get_by_label("Your note").fill("a draft")
        approval.click()
        expect(approval).to_have_attribute("aria-pressed", "true")
        expect(penalty).to_have_attribute("aria-pressed", "false")
        expect(self.page.get_by_label("Your note")).to_have_value("a draft")
        penalty.click()
        expect(penalty).to_have_attribute("aria-pressed", "true")
        box = penalty.bounding_box()
        assert box is not None
        self.assertGreaterEqual(box["height"], 44)
        self.assert_accessible()
        self.assert_fits()

        SavedWord.objects.update(due_on=timezone.localdate())
        self.page.goto(self.url(reverse("lexicon:review", args=["english"])))
        card = self.page.locator("#lexicon-review")
        expect(card).to_contain_text("one chosen meaning")
        self.page.get_by_text("show answer").click()
        expect(card.get_by_text("A penalty intended")).to_be_visible()
        expect(card.get_by_text("An approval, by")).to_be_hidden()
        card.get_by_text("other meanings and Russian").click()
        expect(card.get_by_text("An approval, by")).to_be_visible()
        self.assert_accessible()
        self.assert_fits()
        self.assert_no_js_errors()

    def test_a_word_seen_in_other_quotations(self) -> None:
        self.set_viewport("mobile")
        self.page.goto(self.url(reverse("lexicon:word", args=["english", "trull", "noun"])))
        expect(self.page.locator("mark")).to_have_text("trulls")
        self.page.get_by_role("link", name="fighting", exact=True).click()
        expect(self.page.locator("h1")).to_have_text("fighting")
        self.assert_fits()

    def assert_fits(self) -> None:
        overflow = self.page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
        self.assertLessEqual(overflow, 0)
        self.assert_no_js_errors()
