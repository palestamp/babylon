"""Just enough of MCP (JSON-RPC 2.0 over Streamable HTTP) for a stateless tools server.

Every request is answered with a plain JSON response: no sessions, no streaming, no server-initiated
messages. Only the initialize-handshake protocol versions below are spoken; the 2026-07-28 revision,
which drops the handshake, is not.
"""

import json
import typing as t
from dataclasses import dataclass

from ..services.catalogue import CatalogueError
from .tools import TOOLS, TOOLS_BY_NAME

SUPPORTED_VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26")
SERVER_NAME = "babylon"

INSTRUCTIONS = (
    "Babylon is the user's personal library. It is the source of truth for facts: what they own, have read, "
    "want, and what was rated or written about a book. You do the judging; the tools never rank or recommend.\n"
    "Ids: b<n> is a book (a volume the user has or had), w<n> is a work inside a book. "
    "Ownership state is explicit and never inferred: owned, given away, read-not-owned, wanted.\n"
    "Use find for 'do I own X?', check_many to drop books already known before suggesting them, "
    "library_snapshot for candidates (e.g. states owned, status unread) and reading_history for recent taste."
)

PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602


class RpcError(Exception):
    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class Caller:
    """Who is calling and what they may do (OAuth scopes, or the scopes of an API token)."""

    user: t.Any
    scopes: frozenset[str]


def _error(request_id: t.Any, code: int, message: str) -> dict[str, t.Any]:
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}


def _initialize(params: dict[str, t.Any]) -> dict[str, t.Any]:
    requested = params.get("protocolVersion")
    return {
        "protocolVersion": requested if requested in SUPPORTED_VERSIONS else SUPPORTED_VERSIONS[0],
        "capabilities": {"tools": {"listChanged": False}},
        "serverInfo": {"name": SERVER_NAME, "title": "Babylon library", "version": "1.0"},
        "instructions": INSTRUCTIONS,
    }


def _tool_result(text: str, is_error: bool = False) -> dict[str, t.Any]:
    return {"content": [{"type": "text", "text": text}], "isError": is_error}


def _call_tool(params: dict[str, t.Any], caller: Caller) -> dict[str, t.Any]:
    name = params.get("name")
    tool = TOOLS_BY_NAME.get(name) if isinstance(name, str) else None
    if tool is None:
        raise RpcError(INVALID_PARAMS, f"Unknown tool: {name}")
    arguments = params.get("arguments") or {}
    if not isinstance(arguments, dict):
        raise RpcError(INVALID_PARAMS, "arguments must be an object")
    if tool.scope not in caller.scopes:
        return _tool_result(
            f"This connection lacks the {tool.scope} scope needed for {tool.name}; "
            "reconnect Babylon and grant that access.",
            is_error=True,
        )
    try:
        return _tool_result(tool.handler(arguments))
    except CatalogueError as error:
        return _tool_result(str(error), is_error=True)


def _dispatch(method: str, params: dict[str, t.Any], caller: Caller) -> dict[str, t.Any]:
    if method == "initialize":
        return _initialize(params)
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": [tool.listing() for tool in TOOLS if tool.scope in caller.scopes]}
    if method == "tools/call":
        return _call_tool(params, caller)
    raise RpcError(METHOD_NOT_FOUND, f"Method not found: {method}")


def handle_message(message: t.Any, caller: Caller) -> dict[str, t.Any] | None:
    """The response to one JSON-RPC message, or None if it needs none (a notification or a response)."""
    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
        return _error(None, INVALID_REQUEST, "Not a JSON-RPC 2.0 message")
    method = message.get("method")
    if not isinstance(method, str):
        return None  # a response to a request we never send
    request_id = message.get("id")
    if "id" not in message:
        return None  # notifications (initialized, cancelled, ...) need no answer
    params = message.get("params") or {}
    if not isinstance(params, dict):
        return _error(request_id, INVALID_PARAMS, "params must be an object")
    try:
        return {"jsonrpc": "2.0", "id": request_id, "result": _dispatch(method, params, caller)}
    except RpcError as error:
        return _error(request_id, error.code, str(error))


def handle_body(body: bytes, caller: Caller) -> t.Any:
    """The JSON to send back for a request body, or None when the answer is an empty 202."""
    try:
        payload = json.loads(body)
    except ValueError:
        return _error(None, PARSE_ERROR, "Invalid JSON")
    if isinstance(payload, list):
        if not payload:
            return _error(None, INVALID_REQUEST, "Empty batch")
        responses = [r for r in (handle_message(m, caller) for m in payload) if r is not None]
        return responses or None
    return handle_message(payload, caller)
