#!/usr/bin/env python3
"""
PostToolUse hook (matcher: Bash) that nudges Claude to review CLAUDE.md after a
`git commit` touching areas CLAUDE.md documents. Silent otherwise; fails open.
"""
import json
import os
import re
import subprocess
import sys

DOCUMENTED_AREAS = [
    r"^webapp/library/models\.py$",
    r"^webapp/library/ownership\.py$",
    r"^webapp/library/services/",
    r"^webapp/library/migrations/",
    r"^webapp/library/urls\.py$",
    r"^webapp/library/management/commands/",
    r"^webapp/webapp/settings\.py$",
    r"^pyproject\.toml$",
    r"^Dockerfile$",
    r"^release\.sh$",
    r"^\.claude/commands/",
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
    if "CLAUDE.md" in files:
        return
    matched = [f for f in files if any(re.search(p, f) for p in DOCUMENTED_AREAS)]
    if not matched:
        return

    listed = "\n".join(f"- {f}" for f in matched)
    message = (
        "The commit you just made touched areas documented in CLAUDE.md:\n"
        f"{listed}\n"
        "Check whether CLAUDE.md is now stale or missing something durable "
        "(commands, architecture, domain rules, gotchas). If so, make a minimal edit "
        "and commit it as `docs: update CLAUDE.md`. If nothing durable changed, do "
        "nothing and do not mention this reminder."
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
    try:
        main()
    except Exception:
        pass
    sys.exit(0)
