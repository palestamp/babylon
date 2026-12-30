from datetime import date
from io import BytesIO

from django.urls import reverse
from PIL import Image
from playwright.sync_api import FilePayload, expect

from training.models import CheckIn
from webapp.harness import BrowserTestCase, browser_test


@browser_test
class TestBody(BrowserTestCase):
    def assert_fits(self) -> None:
        self.assertLessEqual(self.page.evaluate("document.documentElement.scrollWidth - window.innerWidth"), 0)

    def test_a_new_check_in_offers_only_the_views_its_day_lacks(self) -> None:
        photo = BytesIO()
        Image.new("RGB", (60, 80), "gray").save(photo, format="JPEG")
        CheckIn.objects.create(user=self.user, day=date(2024, 1, 2), weight=80).photos.create(view="front", jpeg=b"x")
        # as below: the in-memory database can't serve two pictures at once
        self.page.route(
            "**/body-photos/*/", lambda route: route.fulfill(body=photo.getvalue(), content_type="image/jpeg")
        )
        self.page.goto(self.url(reverse("training:measurements_new")))
        picker, views = self.page.locator("input[name=photos]"), self.page.locator(".body-tile select")
        file: FilePayload = {"name": "a.jpg", "mimeType": "image/jpeg", "buffer": photo.getvalue()}
        picker.set_input_files([file])
        expect(views).to_have_value("front")  # today has none
        self.page.get_by_label("day").fill("2024-01-02")
        self.page.get_by_label("day").blur()
        expect(self.page.locator("#on-day")).to_contain_text("80 kg")
        expect(views).to_have_value("")
        expect(views.locator("option[value=front]")).to_be_disabled()
        views.select_option("side")
        self.page.get_by_role("button", name="save", exact=True).click()
        expect(self.page.locator(".training-rows li img")).to_have_count(2)

    def test_log_edit_and_delete_on_a_phone(self) -> None:
        photo = BytesIO()
        Image.new("RGB", (600, 800), "gray").save(photo, format="JPEG")
        files: list[FilePayload] = [
            {"name": f"{n}.jpg", "mimeType": "image/jpeg", "buffer": photo.getvalue()} for n in range(3)
        ]
        # the tests' in-memory database can't serve several pictures at once (a file can); unit tests cover the real ones
        self.page.route(
            "**/body-photos/*/", lambda route: route.fulfill(body=photo.getvalue(), content_type="image/jpeg")
        )
        self.set_viewport("mobile")
        self.page.goto(self.url(reverse("training:measurements")))
        self.page.get_by_role("link", name="add measurement").click()
        expect(self.page.get_by_role("heading", name="Add measurement")).to_be_visible()
        self.wait_for_scripts()
        self.page.get_by_label("weight, kg").fill("81,5")
        self.page.locator("summary", has_text="measurements").click()
        self.page.get_by_label("waist, cm").fill("84")
        picker, views = self.page.locator("input[name=photos]"), self.page.locator(".body-tile select")
        picker.set_input_files(files[:2])
        picker.set_input_files(files[2:])  # a second round adds to the first
        self.assertEqual([view.input_value() for view in views.all()], ["front", "side", "back"])
        views.nth(0).select_option("back")  # the two trade
        self.assertEqual([view.input_value() for view in views.all()], ["back", "side", "front"])
        self.page.locator(".body-tile").nth(1).get_by_role("button", name="remove").click()
        expect(views).to_have_count(2)
        picker.set_input_files(files[:1])
        self.assertEqual([view.input_value() for view in views.all()], ["back", "front", "side"])
        self.assert_fits()
        self.page.get_by_role("button", name="save", exact=True).click()
        row = self.page.locator(".training-rows li")
        expect(row).to_contain_text("81.5 kg")
        expect(row.locator("img")).to_have_count(3)
        self.assert_fits()

        self.wait_for_scripts()
        self.page.get_by_role("button", name="Actions for").click()
        self.page.get_by_role("button", name="edit", exact=True).click()
        self.page.get_by_label("weight, kg").fill("80")
        self.wait_for_scripts()
        expect(views).to_have_count(3)
        self.page.locator(".body-tile").nth(0).get_by_role("button", name="remove").click()
        self.assert_fits()
        self.page.get_by_role("button", name="save", exact=True).click()
        expect(row).to_contain_text("80 kg")
        expect(row.locator("img")).to_have_count(2)

        self.wait_for_scripts()
        self.page.get_by_role("button", name="Actions for").click()
        self.page.once("dialog", lambda dialog: dialog.accept())
        self.page.get_by_role("button", name="delete", exact=True).click()
        expect(self.page.get_by_text("Nothing logged yet.")).to_be_visible()
        self.assertFalse(CheckIn.objects.exists())
        self.assert_no_js_errors()
