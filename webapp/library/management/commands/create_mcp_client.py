from __future__ import annotations

from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser
from oauth2_provider.generators import generate_client_secret
from oauth2_provider.models import get_application_model

# claude.ai (web, desktop, mobile) sends the user back here after they authorize a connector
CLAUDE_CALLBACKS = ["https://claude.ai/api/mcp/auth_callback", "https://claude.com/api/mcp/auth_callback"]


class Command(BaseCommand):
    help = "Register an OAuth client for the MCP connector (the secret is shown once; only its hash is stored)"

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--name", default="Claude", help="Name shown on the consent screen (default: Claude)")
        parser.add_argument(
            "--redirect-uri",
            action="append",
            dest="redirect_uris",
            help="Allowed redirect URI, repeatable (default: the claude.ai callbacks)",
        )

    def handle(self, *args: Any, **options: Any) -> None:
        application = get_application_model()
        name = options["name"]
        if application.objects.filter(name=name).exists():
            raise CommandError(f"A client named '{name}' already exists; delete it in the admin or pick another --name")
        secret = generate_client_secret()
        client = application.objects.create(
            name=name,
            client_type=application.CLIENT_CONFIDENTIAL,
            authorization_grant_type=application.GRANT_AUTHORIZATION_CODE,
            redirect_uris=" ".join(options["redirect_uris"] or CLAUDE_CALLBACKS),
            client_secret=secret,  # hashed on save
        )
        self.stdout.write(self.style.SUCCESS(f"✓ Created OAuth client '{name}'"))
        self.stdout.write(f"Client ID:     {client.client_id}")
        self.stdout.write(f"Client secret: {secret}")
        self.stdout.write("\nIn claude.ai: Settings → Connectors → Add custom connector, then in Advanced settings")
        self.stdout.write("enter the Client ID and secret. Server URL: https://<your-host>/library/mcp")
        self.stdout.write(self.style.WARNING("\n⚠ Store the secret securely! It won't be shown again."))
