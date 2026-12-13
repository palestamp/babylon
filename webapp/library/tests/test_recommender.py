from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from library.tests.factories import make_book


class TestSemanticRecommender(TestCase):
    def setUp(self):
        from library.models import Book

        self.user = get_user_model().objects.create_superuser("rec", password="x")
        self.client.force_login(self.user)
        self.books = {}
        for name in "abcd":
            book = Book(title=name, author="X")
            book.save()
            self.books[name] = book

    def embed(self, name, values):
        from library.models import BookEmbedding

        emb = BookEmbedding(book=self.books[name], model_version="t")
        emb.set_vector(values)
        emb.save()
        return emb

    def embed_all(self):
        self.embed("a", [1, 0, 0])
        self.embed("b", [0.9, 0.1, 0])
        self.embed("c", [0, 1, 0])
        self.embed("d", [-1, 0, 0])

    def test_cosine_similarity_edge_cases(self):
        from library.services.semantic_recommender import cosine_similarity

        self.assertAlmostEqual(cosine_similarity([1, 2, 3], [2, 4, 6]), 1.0)
        self.assertAlmostEqual(cosine_similarity([1, 0], [0, 1]), 0.0)
        self.assertAlmostEqual(cosine_similarity([1, 0], [-1, 0]), -1.0)
        self.assertEqual(cosine_similarity([0, 0], [1, 1]), 0.0)
        self.assertEqual(cosine_similarity([0, 0], [0, 0]), 0.0)
        with self.assertRaises(ValueError):
            cosine_similarity([1], [1, 2])

    def test_vectors_are_stored_normalised_float32(self):
        from library.models import BookEmbedding

        emb = self.embed("a", [3, 4])
        emb.refresh_from_db()
        self.assertEqual(len(bytes(emb.vector)), 8)
        self.assertAlmostEqual(float(sum(emb.embedding_vector**2)), 1.0, places=5)
        zero = BookEmbedding(book=self.books["b"], model_version="t")
        zero.set_vector([0, 0])
        self.assertEqual(list(zero.embedding_vector), [0.0, 0.0])

    def test_similar_books_ranked_and_excludes_self(self):
        from library.services.semantic_recommender import SemanticRecommender

        self.embed_all()
        found = SemanticRecommender().find_similar_books(self.books["a"], limit=2)
        self.assertEqual([b.title for b, _ in found], ["b", "c"])
        self.assertGreater(found[0][1], 0.99)

    def test_book_without_embedding_has_no_similar_books(self):
        from library.services.semantic_recommender import SemanticRecommender

        self.embed("b", [1, 0])
        rec = SemanticRecommender()
        self.assertEqual(rec.find_similar_books(self.books["a"]), [])
        self.assertEqual(rec.generate_recommendations(self.books["a"]), [])

    def test_mismatched_dimensions_are_skipped(self):
        from library.services.semantic_recommender import SemanticRecommender

        self.embed("a", [1, 0, 0])
        self.embed("b", [1, 0])
        self.assertEqual(SemanticRecommender().find_similar_books(self.books["a"]), [])

    def test_generate_stores_recommendations_above_threshold(self):
        from library.models import BookRecommendation
        from library.services.semantic_recommender import SemanticRecommender

        self.embed_all()
        rec = SemanticRecommender()
        rec.generate_recommendations(self.books["a"])
        rec.generate_recommendations(self.books["a"])  # replaces, no duplicates
        stored = BookRecommendation.objects.filter(source_book=self.books["a"])
        self.assertEqual([r.recommended_book.title for r in stored.order_by("-similarity_score")], ["b"])
        first = stored.first()
        assert first is not None
        self.assertEqual(first.recommendation_type, BookRecommendation.Type.SEMANTIC)

    def test_stale_detection_ignores_other_books(self):
        from library.services.semantic_recommender import SemanticRecommender

        self.embed_all()
        rec = SemanticRecommender()
        self.assertTrue(rec.needs_recommendation_update(self.books["a"]))
        rec.generate_recommendations(self.books["a"])
        self.assertFalse(rec.needs_recommendation_update(self.books["a"]))
        # Editing an unrelated book does not make it stale
        other = self.books["c"]
        other.title = "changed"
        other.save()
        self.assertFalse(rec.needs_recommendation_update(self.books["a"]))
        # Its own embedding changing does
        emb = self.books["a"].embedding
        emb.set_vector([0, 0, 1])
        emb.save()
        self.assertTrue(rec.needs_recommendation_update(self.books["a"]))
        # No embedding: nothing to do
        self.assertFalse(rec.needs_recommendation_update(make_book("n")))

    def test_book_page_does_no_writes_and_no_similarity_computation(self):
        from library.models import BookRecommendation
        from library.services.semantic_recommender import SemanticRecommender

        self.embed_all()
        with patch.object(SemanticRecommender, "_similarities") as sim:
            for url in (
                reverse("library:book_detail", args=(self.books["a"].pk,)),
                reverse("library:book_recommendations", args=(self.books["a"].pk,)),
            ):
                self.assertEqual(self.client.get(url).status_code, 200)
            sim.assert_not_called()
        self.assertEqual(BookRecommendation.objects.count(), 0)

    @override_settings(OPENAI_API_KEY="k")
    def test_embedding_change_regenerates_recommendations(self):
        from library.models import BookRecommendation
        from library.services.book_embedder import BookEmbedder

        self.embed("b", [1, 0, 0])
        embedder = BookEmbedder()
        with patch("library.services.book_embedder.embed", return_value=[[0.9, 0.1, 0]]) as embed:
            embedder.generate_embedding(self.books["a"])
            self.assertEqual(embed.call_count, 1)
            self.assertEqual(
                list(
                    BookRecommendation.objects.filter(source_book=self.books["a"]).values_list(
                        "recommended_book__title", flat=True
                    )
                ),
                ["b"],
            )
            # Same embedded text: no new API call
            embedder.generate_embedding(self.books["a"])
            self.assertEqual(embed.call_count, 1)

    def test_list_change_refreshes_embedding(self):
        from library.services import lists

        lst = lists.create_list("Fantasy")
        with patch("library.services.book_embedder.BookEmbedder") as embedder_cls:
            lists.add_books(lst, [self.books["a"].pk, self.books["b"].pk])
            lists.remove_book(lst, self.books["a"].pk)
        generate = embedder_cls.return_value.generate_embeddings_batch
        self.assertEqual(
            [sorted(b.title for b in c.args[0]) for c in generate.call_args_list],
            [["a", "b"], ["a"]],
        )


class SimilarityGoldenTests(TestCase):
    """Fixed vectors with hand-computed cosine scores (stored unit-length)."""

    def test_scores_and_order_match_hand_computed_values(self) -> None:
        from library.models import BookEmbedding
        from library.services.semantic_recommender import SemanticRecommender

        # cos with (1, 0, 0): 0.6 -> 0.6, (1, 1, 0) -> 1/sqrt(2), (0, 1, 0) -> 0, (-3, 4, 0) -> -0.6
        vectors = {
            "source": [1, 0, 0],
            "near": [3, 4, 0],
            "diagonal": [1, 1, 0],
            "orthogonal": [0, 1, 0],
            "opposite": [-3, 4, 0],
        }
        books = {}
        for name, values in vectors.items():
            books[name] = make_book(title=name)
            emb = BookEmbedding(book=books[name], model_version="t")
            emb.set_vector(values)
            emb.save()

        recommender = SemanticRecommender()
        got = [(b.title, round(score, 4)) for b, score in recommender.similar_books(books["source"], limit=10)]
        self.assertEqual(
            got,
            [("diagonal", 0.7071), ("near", 0.6), ("orthogonal", 0.0), ("opposite", -0.6)],
        )

        filtered = recommender.similar_books(books["source"], limit=10, min_similarity=0.5)
        self.assertEqual([b.title for b, _ in filtered], ["diagonal", "near"])
        self.assertEqual(len(recommender.similar_books(books["source"], limit=1)), 1)
