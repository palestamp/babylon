"""`BrowserTestCase.snap` and `recording`: what the Claude workflow shows a change with (`webapp/harness.py`)."""

import os
import tempfile
from pathlib import Path
from unittest.mock import patch

from django.urls import reverse
from playwright.sync_api import expect

from webapp.harness import BrowserTestCase, browser_test


@browser_test
class TestCapture(BrowserTestCase):
    def test_a_screenshot_and_a_video_of_a_signed_in_page_are_saved(self) -> None:
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {"CAPTURE_DIR": folder}):
            self.page.goto(self.url(reverse("home")))
            shot = self.snap("home-mobile")
            with self.recording("walkthrough") as page:
                page.goto(self.url(reverse("home")))
                expect(page.locator(".home-card").first).to_be_visible()  # not sent to the login page

            self.assertEqual(shot.read_bytes()[:8], b"\x89PNG\r\n\x1a\n")
            self.assertEqual((Path(folder) / "walkthrough.webm").read_bytes()[:4], b"\x1a\x45\xdf\xa3")
            self.assertEqual(
                sorted(path.name for path in Path(folder).iterdir()), ["home-mobile.png", "walkthrough.webm"]
            )
        self.assert_no_js_errors()
