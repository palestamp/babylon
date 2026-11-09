from unittest import mock

import numpy as np
from django.urls import reverse
from playwright.sync_api import expect

from library.browser import BrowserTestCase, browser_test
from library.services import library_facets
from library.services.semantic_search import EmbeddingIndex
from library.tests.test_library_facets import planted_index


@browser_test
class TestFacets(BrowserTestCase):
    def setUp(self) -> None:
        super().setUp()
        wolves = [self.make_book(title=f"Wolf {i}", description="wolves howling forest") for i in range(25)]
        stars = [self.make_book(title=f"Star {i}", description="starship galaxy empire") for i in range(15)]
        books = wolves + stars
        matrix = planted_index([25, 15]).matrix
        index = EmbeddingIndex(np.array([b.pk for b in books], dtype=np.int64), matrix)
        library_facets.clear_facets_cache()
        self.addCleanup(library_facets.clear_facets_cache)
        patcher = mock.patch.object(library_facets, "embedding_index", return_value=index)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_map_links_to_a_facet_that_lists_its_books(self) -> None:
        self.page.goto(self.url(reverse("library:library_cost_graph")))
        chart = self.page.locator("#chart-facet-map")
        expect(chart.locator("svg")).to_be_visible()
        expect(chart.locator("path[role='graphics-symbol'], .mark-symbol path").first).to_be_visible()
        self.page.get_by_role("link", name="Howling").first.click()
        expect(self.page.locator(".book-cards-grid .event")).to_have_count(25)
        expect(self.page.locator(".facet-title")).to_contain_text("Howling")
        self.assert_no_js_errors()
