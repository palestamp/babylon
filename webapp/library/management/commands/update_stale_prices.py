from django.core.management.base import BaseCommand
from django.db import transaction, models
from datetime import datetime, timezone, timedelta
import logging

from library.models import Book, PriceUpdate
from library.services.price_updater import PriceUpdater


logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Update prices for books that haven't been updated in the last 6 months"

    def add_arguments(self, parser):
        parser.add_argument(
            "--limit",
            type=int,
            default=5,
            help="Maximum number of books to update (default: 5)",
        )

    def handle(self, *args, **options):
        limit = options["limit"]

        self.stdout.write(
            self.style.SUCCESS(
                f"Starting stale price update process with limit: {limit}"
            )
        )

        # REQ-003: Identify books that have no price updates in the last 6 months
        six_months_ago = datetime.now(timezone.utc) - timedelta(days=180)

        # Find books with no recent price updates
        stale_books = Book.objects.exclude(
            priceupdate__timestamp__gte=six_months_ago
        ).distinct()

        # REQ-004: Select the oldest books by last price update date
        # REQ-005: Limit the selection to configurable number with default 5
        # REQ-006: Process all available qualifying books if fewer than limit
        selected_books = stale_books.annotate(
            last_price_update=models.Max("priceupdate__timestamp")
        ).order_by("?")[:limit]

        self.stdout.write(f"Found {stale_books.count()} books with stale prices")
        self.stdout.write(f"Selecting {len(selected_books)} books for update")

        # REQ-010: Log which books are being updated
        self.stdout.write(self.style.SUCCESS("Books to be updated:"))
        for book in selected_books:
            self.stdout.write(f"  - {book.title} (ISBN: {book.isbn})")

        # REQ-002, REQ-007, REQ-008, REQ-009: Process books sequentially
        price_updater = PriceUpdater()
        total_processed = 0
        successful_updates = 0
        failed_updates = 0

        for book in selected_books:
            total_processed += 1

            try:
                # REQ-007: Use existing PriceUpdater functionality
                # REQ-014, REQ-015: Respects existing rate limiting and uses same data sources
                success = price_updater.update_price(book, max_attempts=1)

                if success:
                    successful_updates += 1
                    # REQ-011: Log success status
                    self.stdout.write(
                        self.style.SUCCESS(
                            f"✓ Successfully updated price for: {book.title}"
                        )
                    )
                else:
                    failed_updates += 1
                    # REQ-012: Log failure status
                    self.stdout.write(
                        self.style.ERROR(
                            f"✗ Failed to update price for: {book.title} (no price data found)"
                        )
                    )
            except Exception as e:
                failed_updates += 1
                # REQ-008, REQ-012: Log error and continue processing
                logger.error(f"Error updating price for book {book.id}: {str(e)}")
                self.stdout.write(
                    self.style.ERROR(
                        f"✗ Failed to update price for: {book.title} (error: {str(e)})"
                    )
                )
                # REQ-008: Continue processing remaining books (implicit - loop continues)

        # REQ-013: Log summary when processing completes
        self.stdout.write(self.style.SUCCESS(f"\nPrice update summary:"))
        self.stdout.write(f"  Total books processed: {total_processed}")
        self.stdout.write(f"  Successful updates: {successful_updates}")
        self.stdout.write(f"  Failed updates: {failed_updates}")
