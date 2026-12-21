# MCP server

One server for the claude.ai connector, shared by every app: a stateless JSON-RPC view at `/library/mcp` (a path kept for connectors already set up; `auth.py`, `protocol.py`).

- `registry.py` finds each app's `<app>/mcp/tools.py`, with `TOOLS` and `INSTRUCTIONS`, so no app imports another; TSV via `text.py`. Each app's tools are described in that app's CLAUDE.md.
- Auth is OAuth (django-oauth-toolkit, only the metadata/authorize/token/revoke routes in `webapp/urls.py`, PKCE S256, scopes `library:read`/`library:write`/`planner:read`/`planner:write`/`training:read`/`training:write`) or an `ApiToken` (every `*:read` scope, never a write); sessions are never accepted.
- Tools and pages share one path: each tool's arguments are a form bound to the call by `forms.py` (`ToolArguments`, `IdField` scoped to the caller, `RowsField`, `bind`; `schema()` reads the input schema off the form), and writes go through the app's own services, so a rule lives once.
- Handlers are `handler(args, user)`; a `Tool.permission` hides the tool from `tools/list` and refuses the call for accounts without it.
- Add a tool by appending to its app's `TOOLS` with a description that states ids, units and values, and put its query budget in that app's `test_query_budgets`.
- Tests: `McpCase` in `webapp/harness.py` (logs in a superuser).
- Setup: `manage.py create_mcp_client` (OAuth client id/secret), `manage.py generate_api_token <user>`.
