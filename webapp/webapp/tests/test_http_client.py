"""The shared outbound HTTP helper (`webapp/http_client.py`) and the rule that every app goes through it."""

import re
from pathlib import Path
from unittest.mock import MagicMock, patch

import requests
from django.conf import settings
from django.test import SimpleTestCase

from webapp import http_client


class PostJsonTests(SimpleTestCase):
    def test_a_post_is_never_retried(self) -> None:
        self.assertNotIn("POST", http_client._retry.allowed_methods or ())

    def test_it_sends_the_body_with_a_timeout_and_raises_on_an_error_status(self) -> None:
        answer = MagicMock()
        answer.raise_for_status.side_effect = requests.HTTPError("422")
        with (
            patch.object(http_client.session, "post", return_value=answer) as post,
            self.assertRaises(requests.HTTPError),
        ):
            http_client.post_json("https://example.com/x", json={"a": 1}, headers={"h": "v"})

        post.assert_called_once_with(
            "https://example.com/x", json={"a": 1}, headers={"h": "v"}, timeout=http_client.DEFAULT_TIMEOUT
        )


class NoBypassTests(SimpleTestCase):
    def test_no_outbound_call_bypasses_the_helper(self) -> None:
        root = Path(settings.BASE_DIR)
        # `request.session.get` is the Django session, not an HTTP call
        pattern = re.compile(r"\brequests\.(get|post|put|delete|head|request)\(|(?<!request\.)\bsession\.(get|post)\(")
        offenders = [
            str(path.relative_to(root))
            for path in root.rglob("*.py")
            if path.name != "http_client.py"
            and not {"tests", "test_browser", "migrations", ".venv"} & set(path.relative_to(root).parts)
            and pattern.search(path.read_text())
        ]
        self.assertEqual(offenders, [])
