"""Screenshots sent with feedback: what is accepted, what is taken out of them, and how they reach the issue."""

from io import BytesIO
from typing import Any
from unittest.mock import MagicMock, patch

import requests
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from PIL import Image

from webapp import http_client, screenshots

ASSET = "https://github.com/user-attachments/assets/00000000-0000-0000-0000-00000000000"


def picture(format: str = "PNG", size: tuple[int, int] = (40, 20), **options: Any) -> SimpleUploadedFile:
    out = BytesIO()
    Image.new("RGB", size, "red").save(out, format=format, **options)
    return SimpleUploadedFile("image", out.getvalue())


class CleanTests(SimpleTestCase):
    def test_a_png_stays_one_and_anything_else_becomes_a_jpeg(self) -> None:
        for format, expected in (("PNG", "png"), ("JPEG", "jpg"), ("WEBP", "jpg"), ("HEIF", "jpg")):
            with self.subTest(format=format):
                self.assertEqual(screenshots.clean(picture(format)).extension, expected)

    def test_a_photo_is_turned_upright_and_loses_its_metadata(self) -> None:
        exif = Image.Exif()
        exif[0x0112] = 6  # taken with the phone on its side
        exif[0x010F] = "A phone"
        cleaned = Image.open(BytesIO(screenshots.clean(picture("JPEG", exif=exif)).data))

        self.assertEqual(cleaned.size, (20, 40))
        self.assertFalse(cleaned.getexif())

    def test_a_png_too_large_for_github_becomes_a_jpeg(self) -> None:
        noise = BytesIO()
        Image.effect_noise((200, 200), 80).save(noise, format="PNG")
        with patch.object(screenshots, "MAX_BYTES", 60_000):  # the noise: a PNG of 103 kB, a JPEG of 32 kB
            cleaned = screenshots.clean(SimpleUploadedFile("noise.png", noise.getvalue()))

        self.assertEqual(cleaned.content_type, "image/jpeg")

    def test_what_is_no_picture_or_too_large_is_refused(self) -> None:
        with self.assertRaisesMessage(screenshots.BadScreenshot, "has to be a PNG"):
            screenshots.clean(SimpleUploadedFile("x.png", b"<svg onload=alert(1)>"))
        with patch.object(screenshots, "MAX_PIXELS", 100), self.assertRaises(screenshots.BadScreenshot):
            screenshots.clean(picture())
        with patch.object(screenshots, "MAX_UPLOAD_MB", 0), self.assertRaises(screenshots.BadScreenshot):
            screenshots.clean(picture())


class PostBytesTests(SimpleTestCase):
    def test_it_sends_the_bytes_and_raises_on_an_error_status(self) -> None:
        answer = MagicMock()
        answer.raise_for_status.side_effect = requests.HTTPError("404")
        with (
            patch.object(http_client.session, "post", return_value=answer) as post,
            self.assertRaises(requests.HTTPError),
        ):
            http_client.post_bytes("https://example.com/x", data=b"abc", params={"a": "1"}, headers={"h": "v"})

        post.assert_called_once_with(
            "https://example.com/x",
            data=b"abc",
            params={"a": "1"},
            headers={"h": "v", "Content-Type": "application/octet-stream"},
            timeout=http_client.DEFAULT_TIMEOUT,
        )


@override_settings(FEEDBACK_GITHUB_TOKEN="ghp_test_token", FEEDBACK_GITHUB_REPO="owner/repo")
class SendTests(TestCase):
    def setUp(self) -> None:
        self.client.defaults["HTTP_HOST"] = "127.0.0.1"
        self.client.force_login(get_user_model().objects.create_superuser("reader", password="pw"))
        issue = {"number": 42, "html_url": "https://github.com/owner/repo/issues/42"}
        self.get = self.mock("get", return_value=MagicMock(json=lambda: {"id": 99}))
        self.post_json = self.mock("post_json", return_value=MagicMock(json=lambda: issue))
        self.post_bytes = self.mock(
            "post_bytes", side_effect=[MagicMock(json=lambda n=n: {"url": f"{ASSET}{n}"}) for n in range(1, 5)]
        )

    def mock(self, name: str, **options: Any) -> MagicMock:
        patcher = patch.object(http_client, name, **options)
        self.addCleanup(patcher.stop)
        mocked: MagicMock = patcher.start()
        return mocked

    def send(self, *files: SimpleUploadedFile) -> Any:
        return self.client.post(
            reverse("feedback"), {"message": "Blocks overlap", "page": "/planner/week/", "screenshots": files}
        )

    def test_the_issue_shows_the_screenshots_in_order(self) -> None:
        response = self.send(picture(), picture("JPEG"))

        self.assertContains(response, "data-sent")
        self.get.assert_called_once()
        self.assertEqual(self.get.call_args.args, ("https://api.github.com/repos/owner/repo",))
        params = [call.kwargs["params"] for call in self.post_bytes.call_args_list]
        self.assertEqual(
            params,
            [
                {"name": "screenshot-1.png", "content_type": "image/png", "repository_id": "99"},
                {"name": "screenshot-2.jpg", "content_type": "image/jpeg", "repository_id": "99"},
            ],
        )
        self.assertEqual(
            self.post_json.call_args.kwargs["json"]["body"],
            f"Blocks overlap\n\n![Screenshot 1]({ASSET}1)\n\n![Screenshot 2]({ASSET}2)\n\n"
            "---\nSent from `/planner/week/` (planner app)",
        )

    def test_without_screenshots_nothing_is_uploaded(self) -> None:
        self.assertContains(self.send(), "data-sent")
        self.get.assert_not_called()
        self.post_bytes.assert_not_called()

    def test_a_refused_upload_files_no_issue(self) -> None:
        self.post_bytes.side_effect = requests.HTTPError("404")
        with self.assertLogs("webapp.feedback", "WARNING"):
            response = self.send(picture())

        self.assertContains(response, "did not accept the screenshots")
        self.assertNotContains(response, "data-sent")
        self.post_json.assert_not_called()

    def test_an_unusable_file_is_refused_and_can_be_corrected_at_once(self) -> None:
        self.assertContains(self.send(SimpleUploadedFile("a.txt", b"hello")), "has to be a PNG")
        self.assertContains(self.send(*[picture() for _ in range(screenshots.MOST + 1)]), "at most 4 screenshots")
        self.post_bytes.assert_not_called()
        self.post_json.assert_not_called()

        self.assertContains(self.send(picture()), "data-sent")
