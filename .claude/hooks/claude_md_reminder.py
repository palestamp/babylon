#!/usr/bin/env python3
"""
PostToolUse hook (matcher: Bash) that nudges Claude to review CLAUDE.md after a
`git commit` touching areas CLAUDE.md documents. Silent otherwise; fails open.
"""

import contextlib
import json
import os
import re
import subprocess
import sys

# (pattern, the CLAUDE.md that documents it); the first match wins.
DOCUMENTED_AREAS = [
    (r"^webapp/library/(models|ownership|urls)\.py$", "webapp/library/CLAUDE.md"),
    (r"^webapp/library/(services|migrations|management/commands|graphql|mcp)/", "webapp/library/CLAUDE.md"),
    (r"^webapp/planner/(models|actions)\.py$", "webapp/planner/CLAUDE.md"),
    (r"^webapp/planner/(services|solver|rules|google|mcp|migrations)/", "webapp/planner/CLAUDE.md"),
    (r"^webapp/training/models\.py$", "webapp/training/CLAUDE.md"),
    (r"^webapp/training/(services|mcp|migrations)/", "webapp/training/CLAUDE.md"),
    (r"^webapp/herodotus/(models|access|views|urls|query_parser|datetime_ext)\.py$", "webapp/herodotus/CLAUDE.md"),
    (r"^(webapp/herodotus/migrations|clients/herodotus)/", "webapp/herodotus/CLAUDE.md"),
    (r"^webapp/tasks/", "webapp/tasks/CLAUDE.md"),
    (r"^webapp/webapp/mcp_server/", "webapp/webapp/mcp_server/CLAUDE.md"),
    (r"^webapp/webapp/admin_panel/", "webapp/webapp/admin_panel/CLAUDE.md"),
    (r"^webapp/webapp/settings\.py$", "CLAUDE.md"),
    (r"^(pyproject\.toml|Dockerfile|release\.sh)$", "CLAUDE.md"),
    (r"^\.claude/commands/", "CLAUDE.md"),
]


def committed_files(project_dir: str) -> list[str]:
    out = subprocess.run(
        ["git", "diff-tree", "--no-commit-id", "--name-only", "-r", "HEAD"],
        cwd=project_dir,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return [line for line in out.splitlines() if line]


def main() -> None:
    data = json.load(sys.stdin)
    command = data.get("tool_input", {}).get("command", "")
    if not re.search(r"\bgit\s+commit\b", command):
        return
    if data.get("tool_response", {}).get("interrupted"):
        return

    project_dir = os.environ.get("CLAUDE_PROJECT_DIR", data.get("cwd", "."))
    files = committed_files(project_dir)
    docs: dict[str, list[str]] = {}
    for f in files:
        for pattern, doc in DOCUMENTED_AREAS:
            if re.search(pattern, f):
                docs.setdefault(doc, []).append(f)
                break
    stale = {doc: fs for doc, fs in docs.items() if doc not in files}
    if not stale:
        return

    listed = "\n".join(f"- {doc}: {', '.join(fs)}" for doc, fs in stale.items())
    message = (
        "The commit you just made touched areas documented in these CLAUDE.md files:\n"
        f"{listed}\n"
        "Check whether each is now stale or missing something durable "
        "(commands, architecture, domain rules, gotchas). If so, make a minimal edit "
        "in that file and commit it as `docs: update CLAUDE.md`. If nothing durable "
        "changed, do nothing and do not mention this reminder."
    )
    print(
        json.dumps(
            {
                "hookSpecificOutput": {
                    "hookEventName": "PostToolUse",
                    "additionalContext": message,
                }
            }
        )
    )


if __name__ == "__main__":
    with contextlib.suppress(Exception):
        main()
    sys.exit(0)
