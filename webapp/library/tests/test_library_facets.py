from unittest.mock import patch

import numpy as np
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from library.models import Book
from library.services import library_facets
from library.services.facet_names import facet_names
from library.services.library_facets import MIN_BOOKS, build_facet_map, effective_facets
from library.services.library_facets import library_facets as get_facets
from library.services.semantic_search import EmbeddingIndex

from .factories import make_book


def planted_index(sizes: list[int], dim: int = 8, seed: int = 1) -> EmbeddingIndex:
    """Unit vectors in len(sizes) well-separated clusters, one axis per cluster plus a little noise."""
    rng = np.random.default_rng(seed)
    rows = []
    for axis, size in enumerate(sizes):
        for _ in range(size):
            vector = np.zeros(dim, dtype=np.float32)
            vector[axis] = 1.0
            vector += rng.normal(0, 0.03, dim).astype(np.float32)
            rows.append(vector / np.linalg.norm(vector))
    return EmbeddingIndex(np.arange(1, len(rows) + 1, dtype=np.int64), np.vstack(rows).astype(np.float32))


class BuildFacetMapTests(TestCase):
    def test_finds_planted_clusters(self) -> None:
        facet_map = build_facet_map(planted_index([30, 20, 10]))
        assert facet_map is not None
        self.assertEqual([facet.size for facet in facet_map.facets], [30, 20, 10])
        self.assertEqual(facet_map.book_count, 60)
        self.assertAlmostEqual(sum(facet.share for facet in facet_map.facets), 1.0)

    def test_samples_come_from_their_own_facet(self) -> None:
        facet_map = build_facet_map(planted_index([20, 20]))
        assert facet_map is not None
        for facet in facet_map.facets:
            self.assertEqual(len(facet.sample_book_ids), 3)
            self.assertEqual(len({(book_id - 1) // 20 for book_id in facet.sample_book_ids}), 1)

    def test_facets_list_every_book_once_with_ranks_and_map_points(self) -> None:
        facet_map = build_facet_map(planted_index([30, 20, 10]))
        assert facet_map is not None
        self.assertEqual([facet.rank for facet in facet_map.facets], [1, 2, 3])
        self.assertEqual(
            sorted(book_id for facet in facet_map.facets for book_id in facet.book_ids), list(range(1, 61))
        )
        self.assertEqual(len(facet_map.points), 60)
        self.assertEqual({point.facet for point in facet_map.points}, {1, 2, 3})
        self.assertLessEqual(max(max(abs(p.x), abs(p.y)) for p in facet_map.points), 1.0 + 1e-6)
        self.assertEqual(facet_map.facet(2), facet_map.facets[1])
        self.assertIsNone(facet_map.facet(0))
        self.assertIsNone(facet_map.facet(4))

    def test_even_library_has_full_evenness(self) -> None:
        facet_map = build_facet_map(planted_index([20, 20, 20]))
        assert facet_map is not None
        self.assertAlmostEqual(facet_map.effective_facets, 3.0)
        self.assertAlmostEqual(facet_map.evenness, 1.0)

    def test_dominant_facet_is_nearly_one_effective_facet(self) -> None:
        facet_map = build_facet_map(planted_index([100, 8, 8]))
        assert facet_map is not None
        self.assertLess(facet_map.effective_facets, 1.8)
        self.assertLess(facet_map.evenness, 0.7)

    def test_too_few_books(self) -> None:
        self.assertIsNone(build_facet_map(planted_index([MIN_BOOKS - 1])))

    def test_deterministic(self) -> None:
        index = planted_index([25, 15, 12])
        self.assertEqual(build_facet_map(index), build_facet_map(index))

    def test_effective_facets(self) -> None:
        self.assertAlmostEqual(effective_facets([5, 5, 5, 5]), 4.0)
        self.assertAlmostEqual(effective_facets([10]), 1.0)
        self.assertAlmostEqual(effective_facets([10, 0]), 1.0)


class LibraryFacetsMemoTests(TestCase):
    def setUp(self) -> None:
        library_facets.clear_facets_cache()
        self.addCleanup(library_facets.clear_facets_cache)

    def test_reuses_the_map_for_the_same_index(self) -> None:
        index = planted_index([20, 20])
        with (
            patch.object(library_facets, "embedding_index", return_value=index),
            patch.object(library_facets, "build_facet_map", wraps=build_facet_map) as build,
        ):
            first = get_facets()
            second = get_facets()
        self.assertIs(first, second)
        self.assertEqual(build.call_count, 1)

    def test_rebuilds_for_a_new_index(self) -> None:
        with patch.object(library_facets, "build_facet_map", wraps=build_facet_map) as build:
            with patch.object(library_facets, "embedding_index", return_value=planted_index([20, 20])):
                get_facets()
            with patch.object(library_facets, "embedding_index", return_value=planted_index([20, 20])):
                get_facets()
        self.assertEqual(build.call_count, 2)


class FacetsOnStatsPageTests(TestCase):
    def setUp(self) -> None:
        self.client.force_login(get_user_model().objects.create_user("u", password="p"))
        library_facets.clear_facets_cache()
        self.addCleanup(library_facets.clear_facets_cache)

    def test_section_hidden_without_embeddings(self) -> None:
        response = self.client.get(reverse("library:library_cost_graph"))
        self.assertNotContains(response, "Facets")

    def test_section_shows_facets_and_sample_titles(self) -> None:
        books = [make_book(f"Title {i}") for i in range(40)]
        index = planted_index([20, 20])
        index = EmbeddingIndex(np.array([b.pk for b in books], dtype=np.int64), index.matrix)
        with patch.object(library_facets, "embedding_index", return_value=index):
            response = self.client.get(reverse("library:library_cost_graph"))
        self.assertContains(response, "Facets")
        self.assertContains(response, "40 books fall into 2 facets")
        self.assertContains(response, reverse("library:facet_detail", args=(1,)))
        self.assertContains(response, 'id="c-library-facet-map-vega-chart"')
        self.assertContains(response, reverse("library:book_detail", args=(books[0].pk,)))


class FacetDetailViewTests(TestCase):
    def setUp(self) -> None:
        self.client.force_login(get_user_model().objects.create_user("u", password="p"))
        library_facets.clear_facets_cache()
        self.addCleanup(library_facets.clear_facets_cache)

    def index_for(self, books: list[Book]) -> EmbeddingIndex:
        index = planted_index([len(books) // 2, len(books) - len(books) // 2])
        return EmbeddingIndex(np.array([b.pk for b in books], dtype=np.int64), index.matrix)

    def test_lists_every_book_of_the_facet_and_none_of_the_others(self) -> None:
        books = [make_book(f"Wolf {i}", description="wolves howling forest") for i in range(20)] + [
            make_book(f"Star {i}", description="starship galaxy empire") for i in range(20)
        ]
        with patch.object(library_facets, "embedding_index", return_value=self.index_for(books)):
            wolves = self.client.get(reverse("library:facet_detail", args=(1,)))
            stars = self.client.get(reverse("library:facet_detail", args=(2,)))
        titles = lambda response: {b.title for b in response.context["page"].object_list}  # noqa: E731
        self.assertEqual(titles(wolves) | titles(stars), {b.title for b in books})
        self.assertTrue(titles(wolves).isdisjoint(titles(stars)))
        self.assertEqual(len(titles(wolves)), 20)
        self.assertContains(wolves, "20 books")

    def test_pages_through_a_big_facet(self) -> None:
        books = [make_book(f"Book {i}") for i in range(120)]
        with patch.object(library_facets, "embedding_index", return_value=self.index_for(books)):
            first = self.client.get(reverse("library:facet_detail", args=(1,)))
            second = self.client.get(reverse("library:facet_detail", args=(1,)), {"page": 2}, HTTP_HX_REQUEST="true")
        self.assertEqual(len(first.context["page"].object_list), 51)
        self.assertContains(first, f'hx-get="{reverse("library:facet_detail", args=(1,))}?page=2"')
        self.assertEqual(len(second.context["page"].object_list), 9)
        self.assertNotContains(second, "<html")

    def test_unknown_facet_is_404(self) -> None:
        with patch.object(library_facets, "embedding_index", return_value=planted_index([20, 20])):
            self.assertEqual(self.client.get(reverse("library:facet_detail", args=(9,))).status_code, 404)
        self.assertEqual(self.client.get(reverse("library:facet_detail", args=(1,))).status_code, 404)


class FacetNamesTests(TestCase):
    def test_names_use_the_words_that_set_a_group_apart(self) -> None:
        wolves = ["wolves howling in the forest at night"] * 6
        stars = ["a starship crosses the galaxy at night"] * 6
        names = facet_names([wolves, stars])
        self.assertIn("Wolves", names[0])
        self.assertNotIn("Night", names[0])  # in every book: says nothing about this group
        self.assertIn("Galaxy", names[1])

    def test_works_across_scripts(self) -> None:
        names = facet_names([["война мир роман"] * 4, ["love novel poem"] * 4, ["война love"]])
        self.assertIn("Война", names[0])

    def test_no_name_when_nothing_repeats(self) -> None:
        self.assertEqual(facet_names([["alpha"], ["beta"]]), ["", ""])
