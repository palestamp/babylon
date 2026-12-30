"""Management commands, with the OpenAI-backed services mocked (offline)."""

from io import StringIO
from unittest.mock import MagicMock, patch

from django.contrib.auth import get_user_model
from django.core.management import CommandError, call_command
from django.test import TestCase, override_settings

from library.models import ApiToken, Book, BookEmbedding, BookRecommendation
from library.tests.factories import make_book, make_list


def run(name, *args, **options):
    out = StringIO()
    call_command(name, *args, stdout=out, **options)
    return out.getvalue()


def embed(book, vector, model_version="text-embedding-3-large"):
    embedding = BookEmbedding(book=book, model_version=model_version)
    embedding.set_vector(vector)
    embedding.save()
    return embedding


class GenerateApiTokenTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_superuser("tok", password="x")

    def test_creates_token_and_prints_it_once(self):
        output = run("generate_api_token", "tok")
        self.assertEqual(self.user.api_tokens.count(), 1)
        self.assertIn("Token: ", output)
        self.assertIn("never expires", output)

    def test_expiry_and_revoke_existing(self):
        ApiToken.issue(self.user)
        output = run("generate_api_token", "tok", expires_in_days=7, revoke_existing=True)
        self.assertIn("Revoked 1 existing token(s)", output)
        self.assertEqual(self.user.api_tokens.count(), 1)
        self.assertIsNotNone(self.user.api_tokens.get().expires_at)

    def test_a_purpose_has_one_working_token(self):
        self.assertIn("#", run("generate_api_token", "tok", purpose="backup"))
        with self.assertRaisesMessage(CommandError, "already has a working token for this: #"):
            run("generate_api_token", "tok", purpose="backup")
        run("generate_api_token", "tok", purpose="backup", revoke_existing=True)
        self.assertEqual(self.user.api_tokens.get().purpose, "backup")
        with self.assertRaisesMessage(CommandError, "100 characters"):
            run("generate_api_token", "tok", purpose="x" * 101)

    def test_unknown_user_and_bad_expiry(self):
        with self.assertRaisesMessage(CommandError, "does not exist"):
            run("generate_api_token", "nobody")
        with self.assertRaisesMessage(CommandError, "at least 1"):
            run("generate_api_token", "tok", expires_in_days=0)


@override_settings(OPENAI_API_KEY="k")
class GenerateEmbeddingsCommandTests(TestCase):
    def setUp(self):
        patcher = patch("library.management.commands.generate_embeddings.BookEmbedder")
        self.embedder = patcher.start().return_value
        self.embedder.model_version = "v1"
        self.embedder.generate_embedding.return_value = MagicMock()
        self.embedder.generate_embeddings_batch.side_effect = lambda books: MagicMock(succeeded=len(books))
        self.addCleanup(patcher.stop)

    @override_settings(OPENAI_API_KEY="")
    def test_requires_an_api_key(self):
        with self.assertRaisesMessage(CommandError, "OPENAI_API_KEY"):
            run("generate_embeddings")

    def test_single_book(self):
        book = make_book("A")
        self.embedder.needs_embedding_update.return_value = True
        self.assertIn("Successfully generated", run("generate_embeddings", book_id=book.pk))
        self.embedder.generate_embedding.assert_called_once_with(book)

    def test_single_book_failure_and_up_to_date_and_dry_run(self):
        book = make_book("A")
        self.embedder.needs_embedding_update.return_value = True
        self.embedder.generate_embedding.return_value = None
        self.assertIn("Failed to generate", run("generate_embeddings", book_id=book.pk))

        self.embedder.needs_embedding_update.return_value = False
        self.assertIn("already has current", run("generate_embeddings", book_id=book.pk))
        self.assertIn("DRY RUN", run("generate_embeddings", book_id=book.pk, force=True, dry_run=True))

    def test_unknown_book(self):
        self.assertIn("does not exist", run("generate_embeddings", book_id=999))

    def test_all_books_in_batches_skips_current_embeddings(self):
        books = [make_book(str(i)) for i in range(5)]
        embed(books[0], [1.0], model_version="v1")
        output = run("generate_embeddings", batch_size=2)
        self.assertIn("Found 4 books", output)
        self.assertEqual(self.embedder.generate_embeddings_batch.call_count, 2)
        self.assertIn("4/4 successful", output)

    def test_force_processes_everything(self):
        books = [make_book(str(i)) for i in range(3)]
        embed(books[0], [1.0], model_version="v1")
        self.assertIn("Found 3 books", run("generate_embeddings", force=True))

    def test_nothing_to_do_and_dry_run_preview(self):
        self.assertIn("already have current", run("generate_embeddings"))
        for i in range(12):
            make_book(f"b{i}")
        output = run("generate_embeddings", dry_run=True)
        self.assertIn("Would process 12 books", output)
        self.assertIn("... and 2 more", output)
        self.embedder.generate_embeddings_batch.assert_not_called()


class GenerateRecommendationsCommandTests(TestCase):
    def setUp(self):
        self.a = make_book("A")
        self.b = make_book("B")
        self.c = make_book("C")
        embed(self.a, [1.0, 0.0])
        embed(self.b, [0.9, 0.1])
        embed(self.c, [0.0, 1.0])

    def test_single_book_generates_recommendations(self):
        output = run("generate_recommendations", book_id=self.a.pk)
        self.assertIn("Generated 1 recommendations for A", output)
        self.assertEqual(
            list(BookRecommendation.objects.filter(source_book=self.a).values_list("recommended_book", flat=True)),
            [self.b.pk],
        )

    def test_single_book_edge_cases(self):
        self.assertIn("does not exist", run("generate_recommendations", book_id=999))
        no_embedding = make_book("D")
        self.assertIn("no embedding", run("generate_recommendations", book_id=no_embedding.pk))
        run("generate_recommendations", book_id=self.a.pk)
        self.assertIn("already has 1 recommendations", run("generate_recommendations", book_id=self.a.pk))
        self.assertIn("DRY RUN", run("generate_recommendations", book_id=self.a.pk, force=True, dry_run=True))
        self.assertIn("No recommendations generated", run("generate_recommendations", book_id=self.c.pk))

    def test_all_books_then_nothing_left(self):
        output = run("generate_recommendations", batch_size=2)
        self.assertIn("Found 3 books", output)
        self.assertIn("Recommendation generation complete", output)
        self.assertTrue(BookRecommendation.objects.exists())
        with patch("library.management.commands.generate_recommendations.SemanticRecommender"):
            self.assertIn("Found", run("generate_recommendations", force=True, dry_run=True))

    def test_no_embeddings(self):
        BookEmbedding.objects.all().delete()
        self.assertIn("already have recommendations", run("generate_recommendations"))
        self.assertIn("No books with embeddings", run("generate_recommendations", force=True))


class ImproveDescriptionCommandTests(TestCase):
    def setUp(self):
        patcher = patch("library.management.commands.improve_description.DescriptionImprover")
        self.improver = patcher.start().return_value
        self.improver.generate_description.return_value = "Better text"
        self.improver.suggest_lists.return_value = []
        self.addCleanup(patcher.stop)
        self.book = make_book("Dune", "Frank Herbert", description="Original")

    def test_applies_description_and_lists(self):
        fantasy = make_list("Fantasy")
        self.improver.suggest_lists.return_value = [fantasy]
        with patch("library.services.book_embedder.BookEmbedder"), patch.object(Book, "save", autospec=True) as save:
            output = run("improve_description", self.book.pk)
        self.assertEqual(self.book.pk, save.call_args.args[0].pk)
        self.assertIn("Successfully improved", output)
        self.assertTrue(fantasy.assignments.filter(book=self.book).exists())

    def test_dry_run_changes_nothing(self):
        output = run("improve_description", self.book.pk, dry_run=True)
        self.assertIn("DRY RUN", output)
        self.book.refresh_from_db()
        self.assertEqual(self.book.description, "Original")

    def test_errors(self):
        with self.assertRaisesMessage(CommandError, "does not exist"):
            run("improve_description", 999)
        empty = make_book("Empty")
        with self.assertRaisesMessage(CommandError, "no description"):
            run("improve_description", empty.pk)
        self.improver.generate_description.return_value = None
        with self.assertRaisesMessage(CommandError, "Failed to improve"):
            run("improve_description", self.book.pk)
