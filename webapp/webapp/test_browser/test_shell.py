from io import BytesIO
from unittest.mock import MagicMock, patch

import requests
from django.test import override_settings
from django.urls import reverse
from PIL import Image
from playwright.sync_api import FilePayload, expect

from webapp.harness import BrowserTestCase, browser_test


@browser_test
class TestShell(BrowserTestCase):
    def test_the_title_leads_home_and_home_links_to_both_apps(self) -> None:
        self.page.goto(self.url(reverse("library:book_list")))
        self.page.click("h2.site-title a")
        self.assertEqual(self.page.url, self.url(reverse("home")))

        self.page.click(".home-card >> text=Planner")
        self.assertEqual(self.page.url, self.url(reverse("planner:week")))
        self.page.click("h2.site-title a")
        self.page.click(".home-card >> text=Library")
        self.assertEqual(self.page.url, self.url(reverse("library:book_list")))

    def test_a_phone_has_a_house_among_the_tabs_instead_of_the_title(self) -> None:
        house = self.page.get_by_role("link", name="home", exact=True)
        self.set_viewport("mobile")
        for name in ("library:book_list", "planner:week", "training:home"):
            with self.subTest(page=name):
                self.page.goto(self.url(reverse(name)))
                expect(self.page.locator(".site-title")).to_be_hidden()
                box = house.bounding_box()
                assert box is not None
                self.assertGreaterEqual(min(box["width"], box["height"]), 40)
                house.click()
                self.assertEqual(self.page.url, self.url(reverse("home")))

        self.set_viewport("desktop")
        self.page.goto(self.url(reverse("planner:week")))
        expect(self.page.locator(".site-title")).to_be_visible()
        expect(self.page.locator(".home-tab")).to_be_hidden()

    def test_the_planner_has_its_own_tabs(self) -> None:
        for name, tab in (
            ("planner:week", "week"),
            ("planner:year", "year"),
            ("planner:series_list", "plan"),
            ("planner:settings", "settings"),
        ):
            with self.subTest(page=name):
                self.page.goto(self.url(reverse(name)))
                self.assertEqual(self.page.locator("ul.nav.nav-tabs a.active").inner_text(), tab)


@browser_test
@override_settings(FEEDBACK_GITHUB_TOKEN="ghp_test_token")
class TestFeedbackBox(BrowserTestCase):
    def test_a_message_is_sent_and_the_box_is_emptied(self) -> None:
        created = {"number": 7, "html_url": "https://github.com/palestamp/babylon/issues/7"}
        self.page.goto(self.url(reverse("planner:week")))
        card = self.page.locator(".feedback-card")
        expect(card).to_be_hidden()

        self.page.click(".feedback-toggle")
        expect(card).to_be_visible()
        self.page.fill("#feedback-message", "Blocks overlap on narrow screens")
        with patch("webapp.feedback.http_client.post_json", return_value=MagicMock(json=lambda: created)) as post:
            self.page.click(".feedback-send")
            expect(self.page.locator("#feedback-result")).to_contain_text("issue #7")

        self.assertEqual(post.call_args.kwargs["json"]["labels"], ["app:planner"])
        self.assertIn("Blocks overlap", post.call_args.kwargs["json"]["body"])
        expect(self.page.locator("#feedback-message")).to_have_value("")
        self.assert_no_js_errors()

    def test_a_failed_send_keeps_the_text(self) -> None:
        self.page.goto(self.url(reverse("library:book_list")))
        self.page.click(".feedback-toggle")
        self.page.fill("#feedback-message", "Search forgets my filter")
        with patch("webapp.feedback.http_client.post_json", side_effect=requests.Timeout()):
            self.page.click(".feedback-send")
            expect(self.page.locator("#feedback-result")).to_contain_text("Not sent")

        expect(self.page.locator("#feedback-message")).to_have_value("Search forgets my filter")

    def put_picture(self, event: str, transfer: str, text: str = "") -> None:
        """Paste or drop a small picture on the message field, as the browser would."""
        self.page.evaluate(
            """async ([event, transfer, text]) => {
                const canvas = document.createElement("canvas");
                canvas.width = canvas.height = 20;
                const blob = await new Promise((done) => canvas.toBlob(done));
                const data = new DataTransfer();
                data.items.add(new File([blob], "image.png", { type: "image/png" }));
                if (text) data.setData("text/plain", text);
                const Kind = event === "paste" ? ClipboardEvent : DragEvent;
                const field = document.querySelector("#feedback-message");
                field.dispatchEvent(new Kind(event, { bubbles: true, cancelable: true, [transfer]: data }));
            }""",
            [event, transfer, text],
        )

    def test_screenshots_are_pasted_dropped_and_chosen_then_sent(self) -> None:
        self.page.goto(self.url(reverse("planner:week")))
        self.page.click(".feedback-toggle")
        self.page.fill("#feedback-message", "Blocks overlap")
        shots = self.page.locator(".feedback-shots img")

        self.put_picture("paste", "clipboardData")
        expect(shots).to_have_count(1)
        self.put_picture("paste", "clipboardData", text="cells copied from a sheet")
        expect(shots).to_have_count(1)
        self.put_picture("drop", "dataTransfer")
        expect(shots).to_have_count(2)
        out = BytesIO()
        Image.new("RGB", (30, 30), "red").save(out, format="PNG")
        chosen: FilePayload = {"name": "a.png", "mimeType": "image/png", "buffer": out.getvalue()}
        with self.page.expect_file_chooser() as chooser:
            self.page.click(".feedback-attach")
        chooser.value.set_files([chosen, chosen, chosen])
        expect(shots).to_have_count(4)
        expect(self.page.locator(".feedback-hint")).to_contain_text("At most 4")
        self.page.get_by_role("button", name="remove screenshot 4").click()
        expect(shots).to_have_count(3)
        self.assert_accessible()

        created = {"number": 7, "html_url": "https://github.com/palestamp/babylon/issues/7"}
        asset = {"url": "https://github.com/user-attachments/assets/1"}
        with (
            patch("webapp.http_client.get", return_value=MagicMock(json=lambda: {"id": 1})),
            patch("webapp.http_client.post_bytes", return_value=MagicMock(json=lambda: asset)) as upload,
            patch("webapp.http_client.post_json", return_value=MagicMock(json=lambda: created)) as post,
        ):
            self.page.click(".feedback-send")
            expect(self.page.locator("#feedback-result")).to_contain_text("issue #7")

        self.assertEqual(upload.call_count, 3)
        self.assertEqual(post.call_args.kwargs["json"]["body"].count("![Screenshot"), 3)
        expect(shots).to_have_count(0)
        self.assert_no_js_errors()

    def test_escape_closes_the_box_and_the_home_page_has_none(self) -> None:
        self.page.goto(self.url(reverse("library:book_list")))
        self.page.click(".feedback-toggle")
        self.page.keyboard.press("Escape")
        expect(self.page.locator(".feedback-card")).to_be_hidden()

        self.page.goto(self.url(reverse("home")))
        expect(self.page.locator(".feedback")).to_have_count(0)
