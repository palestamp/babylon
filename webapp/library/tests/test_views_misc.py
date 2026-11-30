import unittest
from datetime import UTC
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse


class BoldLabelsTests(TestCase):
    def test_lead_ins_are_emphasised(self):
        from library.templatetags.library_extras import bold_labels, render_markdown

        html = bold_labels(render_markdown("Plot.\n\nVibe: calm\n\nGood to know: slow\n\nSimilar to: X"))
        for label in ("Vibe:", "Good to know:", "Similar to:"):
            self.assertIn(f'<strong class="desc-label">{label}</strong>', html)
        self.assertIn("<p>Plot.</p>", html)


class RenderMarkdownSafetyTests(TestCase):
    def render(self, text):
        from library.templatetags.library_extras import render_markdown

        return render_markdown(text)

    def test_raw_html_is_escaped(self):
        out = self.render("Hello <script>alert(1)</script> <img src=x onerror=alert(2)>")
        self.assertNotIn("<script", out)
        self.assertNotIn("<img", out)
        self.assertIn("&lt;script&gt;", out)

    def test_raw_html_block_is_escaped(self):
        out = self.render('<div onclick="x()">hi</div>\n\n<iframe src="//evil"></iframe>')
        self.assertNotIn("<div", out)
        self.assertNotIn("<iframe", out)

    def test_unsafe_url_schemes_are_dropped(self):
        for url in (
            "javascript:alert(3)",
            "JaVaScRiPt:alert(3)",
            "java&#x73;cript:alert(3)",
            "data:text/html,x",
            "vbscript:x",
        ):
            out = self.render(f"[x]({url})")
            self.assertNotIn("href", out, url)
        self.assertNotIn("src=", self.render("![x](javascript:alert(1))"))

    def test_safe_links_are_kept(self):
        for url in ("http://a.com/x", "https://a.com", "mailto:a@b.com", "/library/books/1/"):
            self.assertIn(f'href="{url}"', self.render(f"[x]({url})"))

    def test_normal_markdown_still_renders(self):
        out = self.render("Para *em* **strong**\n\n- a\n- b\n\n# Title\n\n#hashtag")
        self.assertIn("<em>em</em>", out)
        self.assertIn("<strong>strong</strong>", out)
        self.assertIn("<li>a</li>", out)
        self.assertIn("<h1>Title</h1>", out)
        self.assertIn("<p>#hashtag</p>", out)

    def test_repeated_calls_do_not_leak_state(self):
        self.assertEqual(self.render("[a][r]\n\n[r]: http://x.com"), self.render("[a][r]\n\n[r]: http://x.com"))
        self.assertNotIn("href", self.render("[a][r]"))

    def test_no_global_patching(self):
        from markdown.blockprocessors import HashHeaderProcessor

        self.render("x")
        self.assertNotIn("(?P<level>#{1,6}) ", HashHeaderProcessor.RE.pattern.replace("\n", ""))


class PublicPagesTests(TestCase):
    def test_login_page_renders_form(self):
        resp = self.client.get(reverse("login"))
        self.assertContains(resp, "public-panel")
        self.assertContains(resp, 'name="username"')

    def test_login_failure_shows_error(self):
        resp = self.client.post(reverse("login"), {"username": "x", "password": "y"})
        self.assertContains(resp, "alert-danger")

    def test_home_anonymous_redirects_to_login(self):
        resp = self.client.get(reverse("home"))
        self.assertRedirects(resp, f"{reverse('login')}?next=/")

    def test_home_authenticated_links_to_library(self):
        user = get_user_model().objects.create_user("reader", password="pw")
        self.client.force_login(user)
        resp = self.client.get(reverse("home"))
        self.assertContains(resp, "Hi reader")
        self.assertContains(resp, reverse("library:book_list"))
        self.assertContains(resp, reverse("planner:agenda"))  # the two apps are separate entries
        self.assertContains(resp, "<strong>Library</strong>")
        self.assertContains(resp, "<strong>Planner</strong>")
        self.assertContains(resp, 'class="home-card"', count=2)  # two cards

    def test_the_library_header_leads_home_and_has_no_planner_tab(self):
        user = get_user_model().objects.create_user("reader", password="pw")
        self.client.force_login(user)

        resp = self.client.get(reverse("library:book_list"))

        self.assertContains(resp, f'<a href="{reverse("home")}" title="home">')
        self.assertNotContains(resp, reverse("planner:agenda"))


class ImageEndpointTests(TestCase):
    def setUp(self):
        import io

        from PIL import Image

        from library.models import Book, ImageData

        self.user = get_user_model().objects.create_user("reader", password="pw")
        self.book = Book(title="T", author="A", isbn="1")
        self.book.save()
        buf = io.BytesIO()
        Image.new("RGB", (20, 20), "red").save(buf, format="PNG")
        self.image = ImageData(book=self.book, original_image_blob=buf.getvalue())
        self.image.save()
        self.cover = reverse("library:book_cover", args=(self.book.pk,))
        self.thumb = reverse("library:book_thumbnail", args=(self.book.pk,))

    def test_anonymous_is_redirected_to_login(self):
        for url in (self.cover, self.thumb):
            self.assertEqual(self.client.get(url).status_code, 302)

    def test_unknown_book_is_404(self):
        self.client.force_login(self.user)
        for name in ("library:book_cover", "library:book_thumbnail"):
            self.assertEqual(self.client.get(reverse(name, args=(9999,))).status_code, 404)

    def test_content_types_match_the_data(self):
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(self.cover)["Content-Type"], "image/png")
        self.assertEqual(self.client.get(self.thumb)["Content-Type"], "image/jpeg")

    def test_conditional_get_returns_304(self):
        self.client.force_login(self.user)
        etag = self.client.get(self.cover)["ETag"]
        resp = self.client.get(self.cover, HTTP_IF_NONE_MATCH=etag)
        self.assertEqual(resp.status_code, 304)

    def test_changing_image_changes_etag_and_url_version(self):
        from datetime import datetime

        from library.models import Book, ImageData

        self.client.force_login(self.user)
        old_etag = self.client.get(self.cover)["ETag"]
        old_url = Book.objects.select_related("book_image").get(pk=self.book.pk).cover_url
        ImageData.objects.filter(pk=self.book.pk).update(updated_at=datetime(2030, 1, 1, tzinfo=UTC))
        self.assertNotEqual(self.client.get(self.cover)["ETag"], old_etag)
        new_url = Book.objects.select_related("book_image").get(pk=self.book.pk).cover_url
        self.assertNotEqual(old_url, new_url)

    def test_with_cover_builds_urls_without_loading_blobs(self):
        from library.models import Book

        book = Book.objects.with_cover().get(pk=self.book.pk)
        with self.assertNumQueries(0):
            self.assertIn("?v=", book.thumbnail_url)
            self.assertIn("?v=", book.cover_url)
        loaded = book.book_image.get_deferred_fields()
        self.assertEqual(loaded, {"original_image_blob", "thumbnail_image_blob"})

    def test_book_list_and_detail_never_load_image_blobs(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        self.client.force_login(self.user)
        for url in (reverse("library:book_list"), reverse("library:book_detail", args=(self.book.pk,))):
            with CaptureQueriesContext(connection) as ctx:
                self.assertEqual(self.client.get(url).status_code, 200)
            selects = [q["sql"] for q in ctx.captured_queries if "library_imagedata" in q["sql"]]
            self.assertFalse(any("original_image_blob" in s or "thumbnail_image_blob" in s for s in selects), url)

    def test_versioned_url_is_cached_long_unversioned_revalidates(self):
        self.client.force_login(self.user)
        self.assertIn("immutable", self.client.get(self.cover + "?v=1")["Cache-Control"])
        self.assertIn("no-cache", self.client.get(self.cover)["Cache-Control"])


class HealthCheckTests(TestCase):
    def test_healthz_needs_no_login_and_ignores_host(self):
        response = self.client.get("/healthz", HTTP_HOST="unknown.example")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, b"ok")

    def test_healthz_reports_unavailable_database(self):
        with patch("webapp.middleware.connection.cursor", side_effect=Exception("down")):
            response = self.client.get("/healthz")
        self.assertEqual(response.status_code, 503)

    def test_other_pages_still_require_login(self):
        response = self.client.get(reverse("home"))
        self.assertEqual(response.status_code, 302)


class NoRemoteScriptsTests(unittest.TestCase):
    """Front-end libraries are vendored (see static/library/js/VERSIONS.md), never loaded from a CDN."""

    def test_templates_load_no_remote_scripts(self):
        import re
        from pathlib import Path

        templates = Path(__file__).resolve().parent.parent / "templates"
        remote = re.compile(r"<(?:script|link)\b[^>]*\b(?:src|href)=[\"']?(?:https?:)?//", re.I)
        offenders = [
            str(path.relative_to(templates)) for path in templates.rglob("*.html") if remote.search(path.read_text())
        ]
        self.assertEqual(offenders, [])


class BookNewPageAssetsTests(TestCase):
    def test_add_page_renders_with_vendored_scanner(self):
        get_user_model().objects.create_user("u", password="p")
        self.client.login(username="u", password="p")
        response = self.client.get(reverse("library:book_new"))
        self.assertContains(response, "library/js/zxing-library.min.js")
