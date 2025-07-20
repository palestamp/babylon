from django.core.management.base import BaseCommand
from django.db import transaction

from library.models import Book
from library.services.semantic_recommender import SemanticRecommender


class Command(BaseCommand):
    help = "Generate recommendations for books using semantic similarity"

    def add_arguments(self, parser):
        parser.add_argument(
            "--book-id",
            type=int,
            help="Generate recommendations for specific book ID"
        )
        parser.add_argument(
            "--force",
            action="store_true",
            help="Force regenerate recommendations even if they already exist"
        )
        parser.add_argument(
            "--batch-size",
            type=int,
            default=5,
            help="Number of books to process in each batch (default: 5)"
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Show what would be processed without making changes"
        )

    def handle(self, *args, **options):
        book_id = options.get("book_id")
        force = options["force"]
        batch_size = options["batch_size"]
        dry_run = options["dry_run"]

        recommender = SemanticRecommender()

        if book_id:
            # Process single book
            try:
                book = Book.objects.get(id=book_id)
                self._process_single_book(book, recommender, force, dry_run)
            except Book.DoesNotExist:
                self.stdout.write(
                    self.style.ERROR(f"Book with ID {book_id} does not exist")
                )
                return
        else:
            # Process all books with embeddings
            self._process_all_books(recommender, force, batch_size, dry_run)

    def _process_single_book(self, book: Book, recommender: SemanticRecommender, force: bool, dry_run: bool):
        """Process a single book."""
        try:
            embedding = book.embedding
        except:
            self.stdout.write(
                self.style.WARNING(f"Book {book.id} ({book.title}) has no embedding - skipping")
            )
            return

        needs_update = force or recommender.needs_recommendation_update(book)
        
        if not needs_update:
            existing_count = len(recommender.get_recommendations(book))
            self.stdout.write(
                f"Book {book.id} ({book.title}) already has {existing_count} recommendations"
            )
            return

        if dry_run:
            self.stdout.write(
                self.style.WARNING(f"DRY RUN: Would generate recommendations for {book.title}")
            )
            return

        self.stdout.write(f"Generating recommendations for: {book.title}")
        
        with transaction.atomic():
            recommendations = recommender.generate_recommendations(book, force_refresh=force)
            
        if recommendations:
            self.stdout.write(
                self.style.SUCCESS(f"Generated {len(recommendations)} recommendations for {book.title}")
            )
        else:
            self.stdout.write(
                self.style.WARNING(f"No recommendations generated for {book.title}")
            )

    def _process_all_books(self, recommender: SemanticRecommender, force: bool, batch_size: int, dry_run: bool):
        """Process all books with embeddings in batches."""
        # Get books that have embeddings and need recommendations
        books_with_embeddings = Book.objects.filter(embedding__isnull=False)
        
        if force:
            books_query = books_with_embeddings
            self.stdout.write("Processing all books with embeddings (force mode)")
        else:
            # Get books without recommendations
            books_without_recommendations = books_with_embeddings.filter(
                generated_recommendations__isnull=True
            )
            books_query = books_without_recommendations.distinct()
            self.stdout.write("Processing books without recommendations")

        total_books = books_query.count()
        
        if total_books == 0:
            if force:
                self.stdout.write(self.style.WARNING("No books with embeddings found"))
            else:
                self.stdout.write(self.style.SUCCESS("All books with embeddings already have recommendations"))
            return

        self.stdout.write(f"Found {total_books} books to process")

        if dry_run:
            self.stdout.write(self.style.WARNING(f"DRY RUN: Would process {total_books} books"))
            for book in books_query[:10]:  # Show first 10 as preview
                self.stdout.write(f"  - {book.title}")
            if total_books > 10:
                self.stdout.write(f"  ... and {total_books - 10} more")
            return

        # Process books in batches
        processed = 0
        success_count = 0

        for i in range(0, total_books, batch_size):
            batch = list(books_query[i:i + batch_size])
            
            self.stdout.write(f"Processing batch {i//batch_size + 1} ({len(batch)} books)")
            
            with transaction.atomic():
                batch_success = recommender.generate_recommendations_batch(batch)
                success_count += batch_success
                processed += len(batch)
            
            self.stdout.write(
                f"Batch complete: {batch_success}/{len(batch)} successful. "
                f"Total: {processed}/{total_books} processed"
            )

        self.stdout.write(
            self.style.SUCCESS(
                f"Recommendation generation complete: {success_count}/{total_books} successful"
            )
        )

        # Show stats
        stats = recommender.get_recommendation_stats()
        self.stdout.write(f"System stats:")
        self.stdout.write(f"  - Books with embeddings: {stats['total_books_with_embeddings']}")
        self.stdout.write(f"  - Books with recommendations: {stats['total_books_with_recommendations']}")
        self.stdout.write(f"  - Total recommendations: {stats['total_recommendations']}")
        self.stdout.write(f"  - Average recommendations per book: {stats['avg_recommendations_per_book']}")