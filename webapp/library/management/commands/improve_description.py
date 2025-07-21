from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from library.models import Book
from library.services.description_improver import DescriptionImprover


class Command(BaseCommand):
    help = "Improve book description using OpenAI API"

    def add_arguments(self, parser):
        parser.add_argument(
            "book_id", type=int, help="Book ID to improve description for"
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Show what would be changed without making changes",
        )
        parser.add_argument(
            "--api-key",
            type=str,
            help="OpenAI API key (overrides OPENAI_API_KEY env var)",
        )

    def handle(self, *args, **options):
        book_id = options["book_id"]
        dry_run = options["dry_run"]
        api_key = options["api_key"]

        try:
            book = Book.objects.get(id=book_id)
        except Book.DoesNotExist as e:
            raise CommandError(f"Book with ID {book_id} does not exist") from e

        if not book.description:
            raise CommandError(f"Book {book_id} has no description to improve")

        self.stdout.write(
            self.style.SUCCESS(f'Found book: "{book.title}" by {book.author}')
        )
        self.stdout.write(f"Original description: {book.description[:100]}...")

        improved_description = DescriptionImprover(
            api_key=api_key,
        )._improve_description(
            original_description=book.description,
            book_title=book.title or "",
            book_author=book.author or "",
        )

        if not improved_description:
            raise CommandError("Failed to improve description")

        if dry_run:
            self.stdout.write(self.style.WARNING("DRY RUN - No changes made"))
            self.stdout.write("Improved description would be:")
            self.stdout.write(improved_description)
        else:
            with transaction.atomic():
                book.description = improved_description
                book.save()

            self.stdout.write(
                self.style.SUCCESS(
                    f"Successfully improved description for book {book_id}"
                )
            )
            self.stdout.write("New description:")
            self.stdout.write(improved_description)
