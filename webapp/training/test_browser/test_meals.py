from datetime import datetime, time, timedelta
from typing import Any
from uuid import uuid4

from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from playwright.sync_api import Locator, Route, expect

from training.models import Meal, MealEstimate, MealKey
from webapp.harness import BrowserTestCase, browser_test

OVERFLOW = "document.documentElement.scrollWidth - window.innerWidth"


@browser_test
class TestFood(BrowserTestCase):
    @override_settings(OPENAI_API_KEY="")
    def test_mobile_meal(self) -> None:
        self.set_viewport("mobile")
        self.page.goto(self.url(reverse("training:meals")))
        self.page.get_by_placeholder("What did you eat").fill("Омлет и хлеб")
        self.page.get_by_role("button", name="Log meal").click()
        expect(self.page.locator(".meal")).to_contain_text("Омлет и хлеб")
        self.page.get_by_role("button", name="Actions for the meal").click()
        self.page.get_by_role("button", name="edit", exact=True).click()
        self.page.locator(".meal [name=kcal]").fill("430")
        self.page.locator(".meal [name=protein]").fill("25")
        self.page.get_by_role("button", name="save", exact=True).click()
        expect(self.page.locator("h2.training-box-title")).to_contain_text("430 kcal")
        self.assertLessEqual(
            self.page.evaluate("document.documentElement.scrollWidth - window.innerWidth"),
            0,
        )
        self.assert_no_js_errors()

    @override_settings(OPENAI_API_KEY="")
    def test_an_earlier_day_is_logged_in_one_go_and_a_mistake_is_said_in_place(self) -> None:
        self.set_viewport("mobile")
        day = timezone.localdate() - timedelta(days=2)
        self.page.goto(self.url(f"{reverse('training:meals')}?day={day}"))
        self.page.get_by_placeholder("What did you eat").fill("Soup")
        self.page.get_by_label("Eaten").fill(f"{day}T12:00")  # in sight without opening anything
        self.page.locator("summary", has_text="Nutrition").click()
        self.page.get_by_label("kcal").fill("300")
        self.page.get_by_role("button", name="Log meal").click()
        expect(self.page.locator("#add-protein_error")).to_contain_text("Enter both kcal and protein")
        expect(self.page.get_by_label("Protein (g)")).to_be_focused()
        expect(self.page.get_by_placeholder("What did you eat")).to_have_value("Soup")

        self.page.get_by_label("Protein (g)").fill("12")
        self.page.get_by_role("button", name="Log meal").click()

        expect(self.page.locator("h2.training-box-title")).to_contain_text("300 kcal")
        self.assertLessEqual(self.page.evaluate("document.documentElement.scrollWidth - window.innerWidth"), 0)
        self.assert_accessible()

    @override_settings(OPENAI_API_KEY="test")
    def test_polling_preserves_the_next_note(self) -> None:
        self.set_viewport("mobile")
        self.page.goto(self.url(reverse("training:meals")))
        self.page.get_by_placeholder("What did you eat").fill("Eggs")
        self.page.get_by_role("button", name="Log meal").click()
        expect(self.page.locator(".meal")).to_contain_text("estimating")
        self.page.get_by_placeholder("What did you eat").fill("Coffee")
        Meal.objects.of(self.user).filter(status="pending").update(kcal=150, protein=12, status="estimated")
        expect(self.page.locator("h2.training-box-title")).to_contain_text("150 kcal", timeout=9000)
        expect(self.page.get_by_placeholder("What did you eat")).to_have_value("Coffee")
        self.assert_no_js_errors()

    @override_settings(OPENAI_API_KEY="test")
    def test_polling_waits_while_another_meal_is_edited(self) -> None:
        now = timezone.now()
        Meal.objects.create(
            user=self.user, event=uuid4(), note="blurry", status="review", eaten=now - timedelta(seconds=5)
        )
        Meal.objects.create(user=self.user, event=uuid4(), note="eggs", status="pending", asked=now)
        self.set_viewport("mobile")
        self.page.goto(self.url(reverse("training:meals")))
        blurry = self.page.locator(".meal").nth(1)
        blurry.get_by_role("button", name="Actions for the meal").click()
        blurry.get_by_role("button", name="edit", exact=True).click()
        blurry.locator("textarea[name=note]").fill("One small apple")
        self.page.wait_for_timeout(4000)
        expect(blurry.locator("textarea[name=note]")).to_have_value("One small apple")
        self.assertLessEqual(self.page.evaluate("document.documentElement.scrollWidth - window.innerWidth"), 0)
        blurry.get_by_role("button", name="save", exact=True).click()
        expect(self.page.locator("#meal-results")).to_contain_text("One small apple")
        self.assert_no_js_errors()

    def test_deleting_asks_first(self) -> None:
        Meal.objects.create(user=self.user, event=uuid4(), note="eggs")
        self.page.goto(self.url(reverse("training:meals")))
        self.page.get_by_role("button", name="Actions for the meal").click()
        self.page.once("dialog", lambda dialog: dialog.dismiss())
        self.page.get_by_role("button", name="delete", exact=True).click()
        self.assertTrue(Meal.objects.exists())
        self.page.once("dialog", lambda dialog: dialog.accept())
        self.page.get_by_role("button", name="delete", exact=True).click()
        expect(self.page.locator("#meal-results")).to_contain_text("Nothing logged")
        self.assert_no_js_errors()

    def test_reloading_keeps_the_new_key(self) -> None:
        self.page.goto(self.url(reverse("training:meals")))
        self.page.get_by_text("log by voice").click()
        self.page.get_by_text("create key").click()
        expect(self.page.locator("code").first).to_contain_text("meal_")
        issued = MealKey.objects.get().digest
        self.page.reload()
        expect(self.page.get_by_text("Copy this key")).to_have_count(0)
        self.assertEqual(MealKey.objects.get().digest, issued)

    @override_settings(OPENAI_API_KEY="")
    def test_a_recent_meal_is_repeated_with_a_change(self) -> None:
        self.set_viewport("mobile")
        now = timezone.now()
        Meal.objects.create(
            user=self.user,
            event=uuid4(),
            note="Porridge",
            eaten=now - timedelta(days=2),
            kcal=300,
            protein=12,
            source=Meal.Source.HAND,
        )
        self.page.goto(self.url(reverse("training:meals")))
        self.page.locator("summary", has_text="repeat a meal").click()
        self.page.get_by_role("link", name="Porridge").click()

        expect(self.page.get_by_placeholder("What did you eat")).to_have_value("Porridge")
        self.page.get_by_label("kcal").fill("350")
        self.assertLessEqual(self.page.evaluate("document.documentElement.scrollWidth - window.innerWidth"), 0)
        self.assert_accessible()
        self.snap("repeat-meal")
        self.page.get_by_role("button", name="Log meal").click()

        expect(self.page.locator("h2.training-box-title")).to_contain_text("350 kcal · 12 g protein")
        self.assertEqual(Meal.objects.count(), 2)
        self.assert_no_js_errors()

    @override_settings(OPENAI_API_KEY="test")
    def test_the_form_says_what_is_sent_and_works_by_keyboard_on_a_narrow_phone(self) -> None:
        self.page.set_viewport_size({"width": 320, "height": 700})
        self.page.goto(self.url(reverse("training:meals")))
        self.wait_for_scripts()
        about, tick = self.page.locator("#add-estimate-about"), self.page.get_by_label("Estimate with AI")
        expect(tick.first).to_be_checked()
        expect(about).to_contain_text("Sends the note, the photo")
        self.assertLessEqual(self.page.evaluate(OVERFLOW), 0)

        self.page.locator("#add-note").focus()
        self.page.keyboard.type("Skyr")
        self.page.keyboard.press("Tab")
        expect(self.page.locator("#add-photo")).to_be_focused()
        self.page.keyboard.press("Tab")
        self.page.keyboard.press("Enter")
        expect(self.page.locator("#add-kcal")).to_be_visible()
        self.assertLessEqual(self.page.evaluate(OVERFLOW), 0)
        self.page.locator("#add-kcal").fill("120")
        expect(about).to_contain_text("Sends the note, the photo")
        self.page.keyboard.press("Tab")
        self.page.keyboard.type("20")
        expect(about.get_by_text("nothing is sent to the AI")).to_be_visible()
        expect(about.get_by_text("Sends the note")).to_be_hidden()
        self.assert_accessible()
        self.page.keyboard.press("Enter")

        expect(self.page.locator("h2.training-box-title")).to_contain_text("120 kcal · 20 g protein")
        self.assertFalse(MealEstimate.objects.exists())
        self.assert_no_js_errors()

    def earlier(self, note: str, days: int, **fields: Any) -> Meal:
        """A meal at noon, `days` ago."""
        noon = datetime.combine(timezone.localdate() - timedelta(days=days), time(12))
        numbers = {"kcal": 300, "protein": 12, "source": Meal.Source.HAND}
        return Meal.objects.create(
            user=self.user, event=uuid4(), note=note, eaten=timezone.make_aware(noon), **numbers | fields
        )

    def open_editor(self, meal: Meal) -> Locator:
        row = self.page.locator(f"#meal-{meal.pk}")
        row.get_by_role("button", name="Actions for the meal").click()
        row.get_by_role("button", name="edit", exact=True).click()
        return row

    @override_settings(OPENAI_API_KEY="test")
    def test_editing_puts_every_other_action_away_and_cancel_brings_back_what_was_saved(self) -> None:
        self.set_viewport("mobile")
        meal = self.earlier("Stew", 1, source=Meal.Source.STALE)
        day = reverse("training:meals", query={"day": timezone.localdate(meal.eaten).isoformat()})
        self.page.set_viewport_size({"width": 320, "height": 700})
        self.page.goto(self.url(reverse("training:meals", query={"day": "2020-12-30"})))
        title = self.page.locator("h1.training-title")
        box, line = title.bounding_box(), title.evaluate("one => parseFloat(getComputedStyle(one).lineHeight)")
        assert box is not None
        self.assertLess(box["height"], 1.5 * line)  # the long date doesn't break the word beside it
        self.assertLessEqual(self.page.evaluate(OVERFLOW), 0)
        self.page.goto(self.url(day))
        self.wait_for_scripts()
        estimates = self.page.locator("button[value=estimate]")
        expect(estimates).to_have_text("estimate again")

        row = self.open_editor(meal)
        menu, keep = row.locator("[aria-haspopup]"), row.get_by_role("button", name="keep these numbers")
        for gone in (menu, keep, estimates):
            expect(gone).to_be_hidden()
        row.get_by_label("kcal").fill("")
        row.get_by_role("button", name="save", exact=True).click()
        expect(row.locator(".errorlist")).to_contain_text("Enter both kcal and protein")
        self.wait_for_scripts()
        for gone in (menu, keep, estimates):
            expect(gone).to_be_hidden()
        self.assertLessEqual(self.page.evaluate(OVERFLOW), 0)
        self.assert_accessible()

        row.get_by_role("link", name="cancel").click()
        expect(keep).to_be_visible()
        row = self.open_editor(meal)
        expect(row.get_by_label("kcal")).to_have_value("300")
        row.get_by_label("Estimate with AI").check()
        row.get_by_role("button", name="cancel").click()
        expect(menu).to_be_visible()
        row = self.open_editor(meal)
        expect(row.get_by_label("Estimate with AI")).not_to_be_checked()
        row.get_by_role("button", name="cancel").click()
        keep.click()
        expect(self.page.locator("h2.training-box-title")).to_contain_text("300 kcal")
        expect(self.page.locator(".meal s")).to_have_count(0)
        self.assertFalse(MealEstimate.objects.exists())
        self.assert_no_js_errors()

    @override_settings(OPENAI_API_KEY="test")
    def test_an_answer_on_its_way_does_not_close_the_editor_opened_meanwhile(self) -> None:
        now = timezone.now()
        meal = Meal.objects.create(user=self.user, event=uuid4(), note="eggs", status="pending", asked=now, eaten=now)
        self.page.goto(self.url(reverse("training:meals")))
        self.wait_for_scripts()
        held: list[Route] = []
        self.page.route(
            lambda url: url.endswith(f"day={timezone.localdate(now)}"),
            lambda route: held.append(route) if route.request.headers.get("hx-request") else route.fallback(),
        )
        with self.page.expect_request(lambda request: bool(request.headers.get("hx-request")), timeout=10000):
            pass
        row = self.open_editor(meal)
        row.get_by_label("Note").fill("two eggs")
        with self.page.expect_event("requestfinished", lambda request: bool(request.headers.get("hx-request"))):
            held[0].continue_()
        self.page.evaluate("() => new Promise((done) => requestAnimationFrame(() => setTimeout(done)))")
        expect(row.get_by_label("Note")).to_have_value("two eggs")
        expect(row.get_by_label("Note")).to_be_visible()

        row.get_by_role("button", name="cancel").click()
        Meal.objects.update(status="manual", kcal=150, protein=12, source=Meal.Source.HAND)
        self.page.unroute_all(behavior="ignoreErrors")
        expect(self.page.locator("h2.training-box-title")).to_contain_text("150 kcal", timeout=15000)
        self.assert_no_js_errors()

    @override_settings(OPENAI_API_KEY="test")
    def test_an_old_days_meal_is_repeated_there_or_today(self) -> None:
        self.set_viewport("mobile")
        meal = self.earlier("Old stew", 90)
        day = timezone.localdate(meal.eaten)
        here = reverse("training:meals", query={"day": day.isoformat()})
        for today in (False, True):
            with self.subTest(today=today):
                self.page.goto(self.url(here))
                self.page.locator("summary", has_text="repeat a meal").click()
                self.page.get_by_role("link", name="Old stew").first.click()
                eaten = self.page.get_by_label("Eaten").first
                expect(eaten).to_have_value(f"{day}T12:00")
                expect(self.page.locator("#add-estimate")).to_have_count(0)
                self.page.get_by_role("link", name="cancel").click()
                expect(self.page.locator("#add-note")).to_have_value("")
                self.assertEqual(Meal.objects.count(), 1 + today)

                self.page.go_back()
                expect(eaten).to_have_value(f"{day}T12:00")
                self.wait_for_scripts()
                self.page.locator("#add-note").fill("Old stew, cold")
                if today:
                    self.page.get_by_role("button", name="eaten today, now").click()
                    expect(eaten).not_to_have_value(f"{day}T12:00")
                    expect(self.page.locator("#add-note")).to_have_value("Old stew, cold")
                self.assertLessEqual(self.page.evaluate(OVERFLOW), 0)
                self.page.get_by_role("button", name="Log meal").click()
                expect(self.page.locator("#meal-results")).to_contain_text("Old stew, cold")
        self.assertEqual(Meal.objects.filter(note="Old stew, cold", eaten__gt=meal.eaten).count(), 1)
        self.assertEqual(Meal.objects.get(pk=meal.pk).note, "Old stew")
        self.assertFalse(MealEstimate.objects.exists())
        self.assert_no_js_errors()
