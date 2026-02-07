"""
ASGI config for webapp project.

Exposes the ASGI callable as a module-level variable named ``application``.
This composite ASGI app routes:
- /mcp/* -> MCP SSE server for LLM agent access
- /* -> Django application

For more information on this file, see
https://docs.djangoproject.com/en/5.0/howto/deployment/asgi/
"""

import os

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "webapp.settings")

# Django ASGI app must be created before importing MCP server
# (MCP server imports Django models which require settings)
from django.core.asgi import get_asgi_application

django_asgi_app = get_asgi_application()

# Import MCP server after Django is initialized
from library.mcp.server import mcp
# Get the MCP SSE Starlette app
mcp_app = mcp.sse_app()

MCP_PREFIX = "/mcp"


async def application(scope, receive, send):
    """
    Composite ASGI application that routes requests to MCP or Django.

    MCP endpoints:
    - GET /mcp/sse - SSE stream for MCP communication
    - POST /mcp/messages - Message endpoint for MCP requests
    """
    if scope["type"] == "http":
        path = scope.get("path", "")

        # Route /mcp/* to MCP SSE server
        if path.startswith(MCP_PREFIX):
            # Strip the /mcp prefix for the MCP app
            # MCP app expects /sse and /messages, not /mcp/sse
            scope = dict(scope)
            scope["path"] = path[len(MCP_PREFIX) :] or "/"
            scope["raw_path"] = scope["path"].encode()
            await mcp_app(scope, receive, send)
            return

    # Everything else goes to Django
    await django_asgi_app(scope, receive, send)
