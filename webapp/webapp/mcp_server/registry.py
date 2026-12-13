"""The MCP tools of every app. An app offers tools in `<app>/mcp/tools.py`, with `TOOLS` (a list of `Tool`) and
`INSTRUCTIONS` (what the assistant should know about the app); the server finds them there, so no app imports
another."""

import importlib
import importlib.util
import typing as t
from collections.abc import Callable
from dataclasses import dataclass
from functools import cache

from django.apps import apps
from django.contrib.auth.models import PermissionsMixin

Args = dict[str, t.Any]


class ToolError(Exception):
    """A request a tool can't answer; the message says what to ask instead (shown to the assistant)."""


@dataclass(frozen=True)
class Tool:
    """An MCP tool. `handler(arguments, user)` answers a call by `user`, who needs the connection's `scope` and,
    when the tool names one, the `permission` (a Django permission such as "library.keep_reading")."""

    name: str
    description: str
    input_schema: dict[str, t.Any]
    handler: Callable[[Args, t.Any], str]
    scope: str
    permission: str | None = None
    read_only: bool = True
    idempotent: bool = True
    destructive: bool = False

    def allowed(self, user: t.Any, scopes: frozenset[str]) -> bool:
        """Whether `user`, connected with `scopes`, may see and call this tool."""
        if self.scope not in scopes:
            return False
        return self.permission is None or (isinstance(user, PermissionsMixin) and user.has_perm(self.permission))

    def listing(self) -> dict[str, t.Any]:
        return {
            "name": self.name,
            "description": self.description,
            "inputSchema": self.input_schema,
            "annotations": {
                "readOnlyHint": self.read_only,
                "destructiveHint": self.destructive,
                "idempotentHint": self.idempotent,
                "openWorldHint": False,
            },
        }


@dataclass(frozen=True)
class Toolset:
    app: str
    instructions: str
    tools: tuple[Tool, ...]


@cache
def toolsets() -> tuple[Toolset, ...]:
    """The tools of each installed app that has a `mcp.tools` module, in INSTALLED_APPS order."""
    found = []
    for config in apps.get_app_configs():
        name = f"{config.name}.mcp.tools"
        if importlib.util.find_spec(f"{config.name}.mcp") is None or importlib.util.find_spec(name) is None:
            continue
        module = importlib.import_module(name)
        found.append(Toolset(config.label, module.INSTRUCTIONS, tuple(module.TOOLS)))
    return tuple(found)


@cache
def tools_by_name() -> dict[str, Tool]:
    named: dict[str, Tool] = {}
    for toolset in toolsets():
        for tool in toolset.tools:
            if tool.name in named:
                raise ValueError(f"Two MCP tools are called {tool.name}")
            named[tool.name] = tool
    return named


def all_tools() -> list[Tool]:
    return [tool for toolset in toolsets() for tool in toolset.tools]
