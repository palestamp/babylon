"""The feedback box: what is sent to GitHub, who may send, and where the box shows."""

from typing import Any
from unittest.mock import MagicMock, patch

import requests
from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from library import http_client
from webapp import feedback

TOKEN = "ghp_test_token"
ISSUE: dict[str, Any] = {"number": 42, "html_url": "https://github.com/palestamp/babylon/issues/42"}


def github(created: dict[str, Any] = ISSUE) -> Any:
    """Patch the one function that talks to GitHub; the mock answers like a created issue."""
    return patch("webapp.feedback.http_client.post_json", return_value=MagicMock(json=lambda: created))


class IssueTests(SimpleTestCase):
    @override_settings(FEEDBACK_GITHUB_TOKEN=TOKEN, FEEDBACK_GITHUB_REPO="owner/repo")
    def test_the_issue_is_sent_to_the_repo_with_the_apps_label(self) -> None:
        for app in ("library", "planner"):
            with self.subTest(app=app), github() as post:
                number, url = feedback.create_issue(app, "The search is slow\nonly with #about", "/library/?search=x")

                (address,), sent = post.call_args
                self.assertEqual(address, "https://api.github.com/repos/owner/repo/issues")
                self.assertEqual(sent["json"]["title"], "The search is slow")
                self.assertEqual(sent["json"]["labels"], [f"app:{app}"])
                self.assertIn("only with #about", sent["json"]["body"])
                self.assertIn(f"Sent from `/library/?search=x` ({app} app)", sent["json"]["body"])
                self.assertEqual(sent["headers"]["Authorization"], f"Bearer {TOKEN}")
                self.assertEqual((number, url), (42, ISSUE["html_url"]))

    def test_a_long_first_line_is_cut_for_the_title(self) -> None:
        title = feedback.issue_title("word " * 40)

        self.assertEqual(len(title), feedback.TITLE_LENGTH)
        self.assertTrue(title.endswith("…"))

    def test_blank_lines_before_the_text_are_skipped_in_the_title(self) -> None:
        self.assertEqual(feedback.issue_title("\n\n  Hello   there \nmore"), "Hello there")

    @override_settings(FEEDBACK_GITHUB_TOKEN=TOKEN)
    def test_the_page_cannot_break_out_of_its_code_span(self) -> None:
        with github() as post:
            feedback.create_issue("library", "hi", "/library/`\n`**x")

        self.assertIn("Sent from `/library/ **x`", post.call_args.kwargs["json"]["body"])

    @override_settings(FEEDBACK_GITHUB_TOKEN="")
    def test_without_a_token_nothing_is_sent(self) -> None:
        with github() as post, self.assertRaises(feedback.FeedbackUnavailable):
            feedback.create_issue("library", "hi", "/library/")

        post.assert_not_called()

    @override_settings(FEEDBACK_GITHUB_TOKEN=TOKEN)
    def test_a_github_failure_is_reported_without_the_token(self) -> None:
        with (
            patch("webapp.feedback.http_client.post_json", side_effect=requests.ConnectionError(TOKEN)),
            self.assertLogs("webapp.feedback", "WARNING"),
            self.assertRaises(feedback.FeedbackUnavailable) as caught,
        ):
            feedback.create_issue("library", "hi", "/library/")

        self.assertNotIn(TOKEN, str(caught.exception))

    @override_settings(FEEDBACK_GITHUB_TOKEN=TOKEN)
    def test_an_answer_without_an_issue_is_a_failure(self) -> None:
        with (
            github({"message": "Bad credentials"}),
            self.assertLogs("webapp.feedback"),
            self.assertRaises(feedback.FeedbackUnavailable),
        ):
            feedback.create_issue("library", "hi", "/library/")

    def test_only_library_and_planner_pages_have_an_app(self) -> None:
        self.assertEqual(feedback.app_of("/library/"), "library")
        self.assertEqual(feedback.app_of("/planner/week/?day=2026-12-07"), "planner")
        for path in ("/", "/accounts/login/", "/admin/", "/nowhere/", "", "//example.com/library/"):
            with self.subTest(path=path):
                self.assertIsNone(feedback.app_of(path))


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


@override_settings(FEEDBACK_GITHUB_TOKEN=TOKEN)
class FeedbackViewTests(TestCase):
    def setUp(self) -> None:
        self.client.defaults["HTTP_HOST"] = "127.0.0.1"
        self.client.force_login(get_user_model().objects.create_user("reader", password="pw"))
        self.url = reverse("feedback")

    def send(self, message: str = "Needs a dark mode", page: str = "/planner/week/") -> Any:
        return self.client.post(self.url, {"message": message, "page": page})

    def test_a_message_becomes_an_issue_and_the_answer_links_to_it(self) -> None:
        with github() as post:
            response = self.send()

        self.assertEqual(post.call_args.kwargs["json"]["labels"], ["app:planner"])
        self.assertContains(response, "issue #42")
        self.assertContains(response, ISSUE["html_url"])
        self.assertContains(response, "data-sent")

    def test_the_label_follows_the_page(self) -> None:
        with github() as post:
            self.send(page=reverse("library:book_list"))

        self.assertEqual(post.call_args.kwargs["json"]["labels"], ["app:library"])

    def test_bad_requests_are_refused_and_send_nothing(self) -> None:
        cases = {
            "empty": ("   ", "/library/"),
            "too long": ("x" * (feedback.MAX_MESSAGE + 1), "/library/"),
            "home page": ("hi", "/"),
            "other app": ("hi", "/admin/"),
            "no page": ("hi", ""),
        }
        for name, (message, page) in cases.items():
            with self.subTest(case=name), github() as post:
                self.assertEqual(self.send(message, page).status_code, 400)
                post.assert_not_called()

    def test_the_longest_message_is_accepted(self) -> None:
        with github() as post:
            self.assertEqual(self.send("x" * feedback.MAX_MESSAGE, "/library/").status_code, 200)

        post.assert_called_once()

    def test_a_github_failure_keeps_the_text_and_says_so(self) -> None:
        with (
            patch("webapp.feedback.http_client.post_json", side_effect=requests.Timeout()),
            self.assertLogs("webapp.feedback", "WARNING"),
        ):
            response = self.send()

        self.assertContains(response, "Not sent")
        self.assertContains(response, "feedback-error")
        self.assertNotContains(response, "data-sent")

    def test_a_second_message_straight_after_is_held_back(self) -> None:
        with github() as post, patch("webapp.feedback.time", time=MagicMock(side_effect=[1000.0, 1002.0, 1010.0])):
            first, second, third = self.send(), self.send(), self.send()

        self.assertContains(first, "data-sent")
        self.assertContains(second, "wait a few seconds")
        self.assertContains(third, "data-sent")
        self.assertEqual(post.call_count, 2)

    def test_only_a_post_is_accepted(self) -> None:
        self.assertEqual(self.client.get(self.url).status_code, 405)

    def test_anonymous_visitors_are_sent_to_login(self) -> None:
        self.client.logout()

        with github() as post:
            response = self.send()

        self.assertEqual(response.status_code, 302)
        post.assert_not_called()

    @override_settings(FEEDBACK_GITHUB_TOKEN="")
    def test_without_a_token_the_view_does_not_exist(self) -> None:
        self.assertEqual(self.send().status_code, 404)


class FeedbackBoxTests(TestCase):
    def setUp(self) -> None:
        self.client.defaults["HTTP_HOST"] = "127.0.0.1"
        self.client.force_login(get_user_model().objects.create_user("reader", password="pw"))

    @override_settings(FEEDBACK_GITHUB_TOKEN=TOKEN)
    def test_the_box_is_on_library_and_planner_pages(self) -> None:
        for name in ("library:book_list", "library:list_index", "planner:series_list", "planner:week"):
            with self.subTest(page=name):
                response = self.client.get(reverse(name))

                self.assertContains(response, 'class="feedback"')
                self.assertContains(response, f'hx-post="{reverse("feedback")}"')
                self.assertContains(response, f'value="{reverse(name)}"')

    @override_settings(FEEDBACK_GITHUB_TOKEN=TOKEN)
    def test_the_box_names_the_app(self) -> None:
        self.assertContains(self.client.get(reverse("planner:series_list")), "Feedback on the planner")
        self.assertContains(self.client.get(reverse("library:book_list")), "Feedback on the library")

    @override_settings(FEEDBACK_GITHUB_TOKEN=TOKEN)
    def test_the_home_page_has_no_box(self) -> None:
        self.assertNotContains(self.client.get(reverse("home")), 'class="feedback"')

    @override_settings(FEEDBACK_GITHUB_TOKEN="")
    def test_without_a_token_there_is_no_box(self) -> None:
        for name in ("library:book_list", "planner:series_list"):
            with self.subTest(page=name):
                self.assertNotContains(self.client.get(reverse(name)), 'class="feedback"')
