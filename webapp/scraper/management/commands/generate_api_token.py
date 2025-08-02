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

        # Check if token already exists
        token, created = Token.objects.get_or_create(user=user)

        if created:
            self.stdout.write(
                self.style.SUCCESS(f"✓ Created new API token for user '{username}'")
            )
        elif regenerate:
            # Delete and recreate token
            token.delete()
            token = Token.objects.create(user=user)
            self.stdout.write(
                self.style.SUCCESS(f"✓ Regenerated API token for user '{username}'")
            )
        else:
            self.stdout.write(
                self.style.WARNING(
                    f"Token already exists for user '{username}'. "
                    "Use --regenerate to create a new one."
                )
            )

        # Display the token
        self.stdout.write("\n" + "=" * 60)
        self.stdout.write("API TOKEN")
        self.stdout.write("=" * 60)
        self.stdout.write(f"User: {user.username}")
        self.stdout.write(f"Token: {token.key}")
        self.stdout.write("\n" + "=" * 60)
        self.stdout.write("USAGE EXAMPLES")
        self.stdout.write("=" * 60)
        self.stdout.write("curl -H 'Authorization: Token " + token.key + "' \\")
        self.stdout.write(
            "     -X POST http://localhost:8000/scraper/api/execute-searches/"
        )
        self.stdout.write("")
        self.stdout.write("curl -H 'Authorization: Token " + token.key + "' \\")
        self.stdout.write("     http://localhost:8000/scraper/api/search-status/")
        self.stdout.write("=" * 60)

        if created or regenerate:
            self.stdout.write(
                self.style.WARNING(
                    "\n⚠ Store this token securely! It won't be shown again."
                )
            )
