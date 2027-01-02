#!/usr/bin/env python3
"""
PostToolUse hook (matcher: Bash) that nudges Claude to review CLAUDE.md (or a rule in
.claude/rules/) after a `git commit` touching areas it documents. Silent otherwise; fails open.
"""

import contextlib
import json
import os
import re
import subprocess
import sys

SOFT_LIMIT = 10_000  # bytes: a longer file is trimmed before anything is added

# (pattern, the CLAUDE.md or rule that documents it); the first match wins.
DOCUMENTED_AREAS = [
    (r"^webapp/library/(models|ownership|urls)\.py$", "webapp/library/CLAUDE.md"),
    (r"^webapp/library/(services|migrations|management/commands|graphql|mcp)/", "webapp/library/CLAUDE.md"),
    (
        r"^webapp/planner/(google/|services/(google_sync|work_sync|work_calendar)\.py$)",
        ".claude/rules/planner-google.md",
    ),
    (
        r"^webapp/planner/((dialogs|step_panel|palette)\.py$|services/(weekview|yearview|previews|clouds)\.py$)",
        ".claude/rules/planner-pages.md",
    ),
    (r"^webapp/planner/(models|actions)\.py$", "webapp/planner/CLAUDE.md"),
    (r"^webapp/planner/(services|solver|rules|mcp|migrations)/", "webapp/planner/CLAUDE.md"),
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


def listed(doc: str, files: list[str], project_dir: str) -> str:
    path = os.path.join(project_dir, doc)
    size = os.path.getsize(path) if os.path.exists(path) else 0
    long = f" [{size / 1000:.0f} KB, over the limit: remove at least as much as you add]" if size > SOFT_LIMIT else ""
    return f"- {doc}{long}: {', '.join(files)}"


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

    areas = "\n".join(listed(doc, fs, project_dir) for doc, fs in stale.items())
    message = (
        "The commit you just made touched areas documented in these files:\n"
        f"{areas}\n"
        "Check whether each is now stale or missing something durable "
        "(commands, architecture, domain rules, gotchas), and whether something in it can go "
        "because the code, a docstring or docs/ now says it. A fact about one module belongs in "
        "its docstring, not here. If so, make a minimal edit "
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
