from __future__ import annotations

from django.core.management.base import BaseCommand, CommandError
from django.contrib.auth.models import User
from rest_framework.authtoken.models import Token


class Command(BaseCommand):
    """
    Management command to generate API tokens for users.
    """

    help = "Generate or regenerate API token for a user"

    def add_arguments(self, parser) -> None:
        """Add command line arguments."""
        parser.add_argument(
            "username",
            type=str,
            help="Username to generate token for",
        )
        parser.add_argument(
            "--regenerate",
            action="store_true",
            help="Regenerate token if it already exists (deletes old token)",
        )

    def handle(self, *args, **options) -> None:
        """Main command execution logic."""
        username = options["username"]
        regenerate = options["regenerate"]

        try:
            user = User.objects.get(username=username)
        except User.DoesNotExist:
            raise CommandError(f"User '{username}' does not exist")

        token, created = Token.objects.get_or_create(user=user)
        if not created and regenerate:
            token.delete()
            token = Token.objects.create(user=user)
            created = True

        if not created:
            # DRF stores the key in plaintext, but we only print it when it is new.
            self.stdout.write(
                self.style.WARNING(
                    f"Token already exists for user '{username}'. "
                    "Use --regenerate to create a new one (this revokes the old one)."
                )
            )
            return

        self.stdout.write(self.style.SUCCESS(f"✓ Created API token for user '{username}'"))
        self.stdout.write(f"Token: {token.key}")
        self.stdout.write("\nExample:")
        self.stdout.write(f"curl -H 'Authorization: Token {token.key}' \\")
        self.stdout.write("     -H 'Content-Type: application/json' \\")
        self.stdout.write("     -d '{\"query\": \"{ books(limit: 5) { title author } }\"}' \\")
        self.stdout.write("     http://127.0.0.1:8000/library/api/graphql/")
        self.stdout.write(
            self.style.WARNING("\n⚠ Store this token securely! It won't be shown again.")
        )
