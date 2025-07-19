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
            self.style.SUCCESS(f"Starting stale price update process with limit: {limit}")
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
            last_price_update=models.Max('priceupdate__timestamp')
        ).order_by('last_price_update')[:limit]
        
        self.stdout.write(f"Found {stale_books.count()} books with stale prices")
        self.stdout.write(f"Selecting {len(selected_books)} books for update")
        
        # REQ-002: Run the stale price update process
        for book in selected_books:
            self.stdout.write(f"Processing: {book.title} (ISBN: {book.isbn})")
            # More implementation will follow in subsequent requirements