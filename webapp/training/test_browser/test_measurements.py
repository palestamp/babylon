from io import BytesIO

from django.urls import reverse
from PIL import Image
from playwright.sync_api import expect

from training.models import CheckIn
from webapp.harness import BrowserTestCase, browser_test


@browser_test
class TestBody(BrowserTestCase):
    def assert_fits(self) -> None:
        self.assertLessEqual(self.page.evaluate("document.documentElement.scrollWidth - window.innerWidth"), 0)

    def test_log_edit_and_delete_on_a_phone(self) -> None:
        photo = BytesIO()
        Image.new("RGB", (600, 800), "gray").save(photo, format="JPEG")
        # the tests' in-memory database can't serve several pictures at once (a file can); unit tests cover the real ones
        self.page.route(
            "**/body-photos/*/", lambda route: route.fulfill(body=photo.getvalue(), content_type="image/jpeg")
        )
        self.set_viewport("mobile")
        self.page.goto(self.url(reverse("training:measurements")))
        self.page.get_by_label("weight, kg").fill("81,5")
        self.page.get_by_text("measurements", exact=True).click()
        self.page.get_by_label("waist, cm").fill("84")
        for view in ("front", "side", "back"):
            self.page.locator(f"input[name={view}]").set_input_files(
                {"name": f"{view}.jpg", "mimeType": "image/jpeg", "buffer": photo.getvalue()}
            )
        expect(self.page.get_by_text("front.jpg")).to_be_visible()
        self.assert_fits()
        self.page.get_by_role("button", name="log", exact=True).click()
        row = self.page.locator(".training-rows li")
        expect(row).to_contain_text("81.5 kg")
        expect(row.locator("img")).to_have_count(3)
        self.assert_fits()

        self.page.get_by_role("button", name="Actions for").click()
        self.page.get_by_role("button", name="edit", exact=True).click()
        self.page.get_by_label("weight, kg").fill("80")
        self.assert_fits()
        self.page.get_by_role("button", name="save", exact=True).click()
        expect(row).to_contain_text("80 kg")

        self.page.get_by_role("button", name="Actions for").click()
        self.page.once("dialog", lambda dialog: dialog.accept())
        self.page.get_by_role("button", name="delete", exact=True).click()
        expect(self.page.get_by_text("Nothing logged yet.")).to_be_visible()
        self.assertFalse(CheckIn.objects.exists())
        self.assert_no_js_errors()
