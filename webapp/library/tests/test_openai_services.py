"""BookEmbedder and DescriptionImprover against a mocked OpenAI client (offline)."""

from unittest.mock import MagicMock, patch

from django.test import TestCase

from library.models import BookEmbedding, List
from library.services.book_embedder import BookEmbedder
from library.services.description_improver import DescriptionImprover
from library.tests.factories import make_book, make_list


def _embedding_response(vector):
    response = MagicMock()
    response.data = [MagicMock(embedding=vector)]
    return response


def _chat_response(content):
    response = MagicMock()
    response.choices = [MagicMock(message=MagicMock(content=content))]
    return response


class BookEmbedderTests(TestCase):
    def setUp(self):
        patcher = patch("library.services.book_embedder.OpenAI")
        self.openai = patcher.start().return_value
        self.addCleanup(patcher.stop)
        self.openai.embeddings.create.return_value = _embedding_response([1.0, 0.0, 0.0])
        self.embedder = BookEmbedder(api_key="test-key")

    def test_text_representation_includes_metadata_and_lists(self):
        book = make_book(
            "Dune",
            "Frank Herbert",
            description="Spice\n  and   sand",
            publisher="Chilton",
            first_publish_year=1965,
            language_code="en",
        )
        make_list("Sci-fi", [book])
        text = self.embedder._create_text_representation(book)
        self.assertEqual(
            text.splitlines(),
            [
                "Title: Dune",
                "Author: Frank Herbert",
                "Description: Spice and sand",
                "Categories: Sci-fi",
                "Publisher: Chilton",
                "Published: 1965",
                "Language: en",
            ],
        )

    def test_generate_embedding_stores_unit_vector_and_hash(self):
        book = make_book("Dune")
        with patch("library.services.book_embedder.SemanticRecommender") as rec:
            result = self.embedder.generate_embedding(book)
        assert result is not None
        self.assertEqual(result.model_version, "text-embedding-3-large")
        self.assertEqual(len(result.input_hash), 64)
        self.assertEqual(list(BookEmbedding.objects.get(book=book).embedding_vector), [1.0, 0.0, 0.0])
        rec.return_value.generate_recommendations.assert_called_once_with(book)

    def test_unchanged_input_is_not_re_embedded(self):
        book = make_book("Dune")
        with patch("library.services.book_embedder.SemanticRecommender"):
            first = self.embedder.generate_embedding(book)
            second = self.embedder.generate_embedding(book)
        assert first is not None and second is not None
        self.assertEqual(first.pk, second.pk)
        self.assertEqual(self.openai.embeddings.create.call_count, 1)

    def test_changed_input_updates_existing_embedding(self):
        book = make_book("Dune")
        with patch("library.services.book_embedder.SemanticRecommender"):
            self.embedder.generate_embedding(book)
            book.title = "Dune Messiah"
            self.openai.embeddings.create.return_value = _embedding_response([0.0, 1.0, 0.0])
            self.embedder.generate_embedding(book)
        self.assertEqual(BookEmbedding.objects.filter(book=book).count(), 1)
        self.assertEqual(list(BookEmbedding.objects.get(book=book).embedding_vector), [0.0, 1.0, 0.0])

    def test_missing_api_key_returns_none(self):
        with patch.dict("os.environ", {}, clear=True):
            embedder = BookEmbedder()
        self.assertIsNone(embedder.generate_embedding(make_book("Dune")))
        self.openai.embeddings.create.assert_not_called()

    def test_empty_book_returns_none(self):
        book = make_book("", "")
        self.assertIsNone(self.embedder.generate_embedding(book))

    def test_api_error_is_swallowed(self):
        self.openai.embeddings.create.side_effect = RuntimeError("boom")
        self.assertIsNone(self.embedder.generate_embedding(make_book("Dune")))
        self.assertFalse(BookEmbedding.objects.exists())

    def test_batch_counts_successes(self):
        books = [make_book("A"), make_book("B")]
        self.openai.embeddings.create.side_effect = [
            _embedding_response([1.0, 0.0]),
            RuntimeError("boom"),
        ]
        with patch("library.services.book_embedder.SemanticRecommender"):
            self.assertEqual(self.embedder.generate_embeddings_batch(books), 1)

    def test_needs_embedding_update(self):
        book = make_book("Dune")
        self.assertTrue(self.embedder.needs_embedding_update(book))
        embedding = BookEmbedding(book=book, model_version="old")
        embedding.set_vector([1.0])
        embedding.save()
        book = type(book).objects.get(pk=book.pk)
        self.assertTrue(self.embedder.needs_embedding_update(book))
        embedding.model_version = self.embedder.model_version
        embedding.save()
        book = type(book).objects.get(pk=book.pk)
        self.assertFalse(self.embedder.needs_embedding_update(book))


class DescriptionImproverTests(TestCase):
    def setUp(self):
        patcher = patch("library.services.description_improver.OpenAI")
        self.openai = patcher.start().return_value
        self.addCleanup(patcher.stop)
        self.improver = DescriptionImprover(api_key="test-key")

    def test_generate_description_sends_title_and_author(self):
        self.openai.chat.completions.create.return_value = _chat_response("A desert planet.")
        result = self.improver.generate_description("Dune", "Frank Herbert")
        self.assertEqual(result, "A desert planet.")
        kwargs = self.openai.chat.completions.create.call_args.kwargs
        self.assertEqual(kwargs["model"], "gpt-4o-mini")
        self.assertIn("Title: Dune", kwargs["messages"][1]["content"])
        self.assertIn("Author: Frank Herbert", kwargs["messages"][1]["content"])

    def test_improve_description_replaces_description(self):
        self.openai.chat.completions.create.return_value = _chat_response("New text")
        book = make_book("Dune", "Frank Herbert", description="old")
        self.assertEqual(self.improver.improve_description(book).description, "New text")

    def test_improve_description_skips_books_without_author(self):
        book = make_book("Dune", "", description="old")
        self.assertEqual(self.improver.improve_description(book).description, "old")
        self.openai.chat.completions.create.assert_not_called()

    def test_suggest_lists_returns_only_existing_lists_and_never_creates(self):
        existing = make_list("Fantasy")
        self.openai.chat.completions.create.return_value = _chat_response(
            "#fiction #fantasy #Epic-Fantasy"
        )
        self.assertEqual(self.improver.suggest_lists("LOTR", "Tolkien"), [existing])
        self.assertEqual(List.objects.count(), 1)

    def test_suggest_lists_handles_empty_answer(self):
        self.openai.chat.completions.create.return_value = _chat_response(None)
        self.assertEqual(self.improver.suggest_lists("LOTR", "Tolkien"), [])
