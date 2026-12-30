from typing import Any

from django.contrib.auth.models import User
from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.db import transaction

from library.models import ApiToken


class Command(BaseCommand):
    help = "Create a GraphQL API token for a user (shown once; only its hash is stored)"

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("username", type=str, help="Username to create a token for")
        parser.add_argument(
            "--expires-in-days",
            type=int,
            default=None,
            help="Days until the token expires (default: never)",
        )
        parser.add_argument("--purpose", default="", help="What uses it, such as 'backup script'")
        parser.add_argument(
            "--revoke-existing",
            action="store_true",
            help="Delete the user's existing tokens first (rotation)",
        )

    def handle(self, *args: Any, **options: Any) -> None:
        username = options["username"]
        days = options["expires_in_days"]
        if days is not None and days < 1:
            raise CommandError("--expires-in-days must be at least 1")
        try:
            user = User.objects.get(username=username)
        except User.DoesNotExist as exc:
            raise CommandError(f"User '{username}' does not exist") from exc

        purpose = options["purpose"].strip()
        longest = ApiToken._meta.get_field("purpose").max_length
        if longest is not None and len(purpose) > longest:
            raise CommandError(f"--purpose may have {longest} characters")

        with transaction.atomic():
            if options["revoke_existing"]:
                revoked, _ = user.api_tokens.all().delete()
                self.stdout.write(f"Revoked {revoked} existing token(s) for '{username}'")
            existing = ApiToken.same_purpose(user, purpose)
            if existing is not None:
                raise CommandError(f"'{username}' already has a working token for this: {existing.label}")
            token, key = ApiToken.issue(user, expires_in_days=days, purpose=purpose)
        expiry = f", expires {token.expires_at:%Y-%m-%d}" if token.expires_at else ", never expires"
        self.stdout.write(self.style.SUCCESS(f"✓ Created API token {token.label} for user '{username}'{expiry}"))
        self.stdout.write(f"Token: {key}")
        self.stdout.write("\nExample:")
        self.stdout.write(f"curl -H 'Authorization: Token {key}' \\")
        self.stdout.write("     -H 'Content-Type: application/json' \\")
        self.stdout.write('     -d \'{"query": "{ books(limit: 5) { title author } }"}\' \\')
        self.stdout.write("     http://127.0.0.1:8000/library/api/graphql/")
        self.stdout.write(self.style.WARNING("\n⚠ Store this token securely! It won't be shown again."))
