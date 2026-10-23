import typing as t

from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.db.models import Q

from library.models import Book
from library.services.ai import ai_enabled
from library.services.book_embedder import BookEmbedder


class Command(BaseCommand):
    help = "Generate embeddings for books using OpenAI API"

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument(
            "--book-id", type=int, help="Generate embedding for specific book ID"
        )
        parser.add_argument(
            "--force",
            action="store_true",
            help="Force regenerate embeddings even if they already exist",
        )
        parser.add_argument(
            "--batch-size",
            type=int,
            default=10,
            help="Number of books to process in each batch (default: 10)",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Show what would be processed without making changes",
        )

    def handle(self, *args: t.Any, **options: t.Any) -> None:
        book_id = options.get("book_id")
        force = options["force"]
        batch_size = options["batch_size"]
        dry_run = options["dry_run"]

        if not ai_enabled():
            raise CommandError("OPENAI_API_KEY is not configured")

        embedder = BookEmbedder()

        if book_id:
            # Process single book
            try:
                book = Book.objects.get(id=book_id)
                self._process_single_book(book, embedder, force, dry_run)
            except Book.DoesNotExist:
                self.stdout.write(
                    self.style.ERROR(f"Book with ID {book_id} does not exist")
                )
                return
        else:
            # Process all books
            self._process_all_books(embedder, force, batch_size, dry_run)

    def _process_single_book(
        self, book: Book, embedder: BookEmbedder, force: bool, dry_run: bool
    ) -> None:
        """Process a single book."""
        needs_update = force or embedder.needs_embedding_update(book)

        if not needs_update:
            self.stdout.write(
                f"Book {book.id} ({book.title}) already has current embedding"
            )
            return

        if dry_run:
            self.stdout.write(
                self.style.WARNING(
                    f"DRY RUN: Would generate embedding for {book.title}"
                )
            )
            return

        self.stdout.write(f"Generating embedding for: {book.title}")

        # No transaction: it would hold the SQLite write lock during the OpenAI call
        result = embedder.generate_embedding(book)

        if result:
            self.stdout.write(
                self.style.SUCCESS(f"Successfully generated embedding for {book.title}")
            )
        else:
            self.stdout.write(
                self.style.ERROR(f"Failed to generate embedding for {book.title}")
            )

    def _process_all_books(
        self, embedder: BookEmbedder, force: bool, batch_size: int, dry_run: bool
    ) -> None:
        """Process all books in batches."""
        # Get books that need embedding generation
        if force:
            books_query = Book.objects.all()
            self.stdout.write("Processing all books (force mode)")
        else:
            # Get books without embeddings or with outdated embeddings
            books_query = Book.objects.filter(
                Q(embedding__isnull=True)
                | ~Q(embedding__model_version=embedder.model_version)
            )
            self.stdout.write("Processing books without current embeddings")

        total_books = books_query.count()

        if total_books == 0:
            self.stdout.write(
                self.style.SUCCESS("All books already have current embeddings")
            )
            return

        self.stdout.write(f"Found {total_books} books to process")

        if dry_run:
            self.stdout.write(
                self.style.WARNING(f"DRY RUN: Would process {total_books} books")
            )
            for book in books_query[:10]:  # Show first 10 as preview
                self.stdout.write(f"  - {book.title}")
            if total_books > 10:
                self.stdout.write(f"  ... and {total_books - 10} more")
            return

        # Process books in batches
        processed = 0
        success_count = 0

        # Key-based cursor, so batch windows don't shift as embeddings are
        # created. No transaction: each embedding is saved on its own and none
        # spans an API call.
        last_pk = 0
        batch_number = 0
        while True:
            batch = list(books_query.filter(pk__gt=last_pk).order_by("pk")[:batch_size])
            if not batch:
                break
            last_pk = batch[-1].pk
            batch_number += 1

            self.stdout.write(f"Processing batch {batch_number} ({len(batch)} books)")

            batch_success = embedder.generate_embeddings_batch(batch).succeeded
            success_count += batch_success
            processed += len(batch)

            self.stdout.write(
                f"Batch complete: {batch_success}/{len(batch)} successful. "
                f"Total: {processed}/{total_books} processed"
            )

        self.stdout.write(
            self.style.SUCCESS(
                f"Embedding generation complete: {success_count}/{total_books} successful"
            )
        )
