import typing as t

from django.contrib.auth.models import User
from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.db import transaction

from library.models import Book
from library.services import lists as list_service
from library.services.ai import AIUnavailable
from library.services.book_embedder import refresh_embedding
from library.services.description_improver import DescriptionImprover


class Command(BaseCommand):
    help = "Improve book description using OpenAI API"

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("book_id", type=int, help="Book ID to improve description for")
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Show what would be changed without making changes",
        )

    def handle(self, *args: t.Any, **options: t.Any) -> None:
        book_id = options["book_id"]
        dry_run = options["dry_run"]

        try:
            book = Book.objects.get(id=book_id)
        except Book.DoesNotExist as exc:
            raise CommandError(f"Book with ID {book_id} does not exist") from exc

        if not book.description:
            raise CommandError(f"Book {book_id} has no description to improve")

        self.stdout.write(self.style.SUCCESS(f'Found book: "{book.title}" by {book.author}'))
        self.stdout.write(f"Original description: {book.description[:100]}...")

        improver = DescriptionImprover()
        try:
            improved_description = improver.generate_description(
                book_title=book.title or "",
                book_author=book.author or "",
            )
            owner = User.objects.filter(is_superuser=True).order_by("pk").first()  # whose lists to add the book to
            suggested_lists = improver.suggest_lists(
                owner.pk if owner else None,
                book_title=book.title or "",
                book_author=book.author or "",
            )
        except AIUnavailable as e:
            raise CommandError(f"AI unavailable: {e}") from e

        if not improved_description:
            raise CommandError("Failed to improve description")

        if dry_run:
            self.stdout.write(self.style.WARNING("DRY RUN - No changes made"))
            self.stdout.write("Improved description would be:")
            self.stdout.write(improved_description)
            self.stdout.write("Would add to lists: " + ", ".join(book_list.name for book_list in suggested_lists))
        else:
            with transaction.atomic():
                book.description = improved_description
                book.save()
                for list_ in suggested_lists:
                    list_service.add_books(list_, [book.pk])
            refresh_embedding(book)

            self.stdout.write(self.style.SUCCESS(f"Successfully improved description for book {book_id}"))
            self.stdout.write("New description:")
            self.stdout.write(improved_description)
