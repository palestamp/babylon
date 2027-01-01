"""Whether an event asks Claude to work, on which issue and with which model.

Reads the event (`GITHUB_EVENT_NAME`, `GITHUB_EVENT_PATH`), `REPO`, `OWNER` and `GH_TOKEN`; writes `issue`, `pr` and
`model` to `GITHUB_OUTPUT`, all empty when there is nothing to do.
"""

import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .context import Api, gh_api
from .marks import ACTIONS_BOT, BRANCH_PREFIX, OPUS, OPUS_LABEL, REPORT_MARKER, SONNET, TRIGGER_LABELS


@dataclass(frozen=True)
class Job:
    issue: int
    pr: int | None
    model: str


def open_pull_request(api: Api, repo: str, issue: int) -> int | None:
    owner = repo.split("/", maxsplit=1)[0]
    found = api(f"repos/{repo}/pulls?state=open&head={owner}:{BRANCH_PREFIX}{issue}", False)
    return found[0]["number"] if found else None


def labelled(api: Api, repo: str, owner: str, event: dict[str, Any]) -> tuple[int, int | None] | None:
    """(issue, its open pull request) for a trigger label on an open issue of the owner's."""
    issue = event["issue"]
    if event["label"]["name"] not in TRIGGER_LABELS or "pull_request" in issue:
        return None
    if issue["user"]["login"] != owner or issue["state"] != "open":
        return None
    return issue["number"], open_pull_request(api, repo, issue["number"])


def dispatched(api: Api, repo: str, owner: str, event: dict[str, Any]) -> tuple[int, int | None] | None:
    """(issue, its open pull request) for a card moved on the board (`board.watch`), or a run started by hand."""
    number = str((event.get("inputs") or {}).get("issue") or "")
    if not number.isdecimal():
        return None
    issue = api(f"repos/{repo}/issues/{number}", False)
    if not issue or "pull_request" in issue or issue["user"]["login"] != owner or issue["state"] != "open":
        return None
    return issue["number"], open_pull_request(api, repo, issue["number"])


def commented(api: Api, repo: str, owner: str, event: dict[str, Any]) -> tuple[int, int | None] | None:
    """(issue, pull request) for an `@claude` comment by the owner on a pull request of ours."""
    issue, comment = event["issue"], event["comment"]
    if "pull_request" not in issue or comment["user"]["login"] != owner:
        return None
    # our own reports are posted with the owner's token, so they are told apart by their mark
    if "@claude" not in comment["body"] or REPORT_MARKER in comment["body"]:
        return None
    pr = api(f"repos/{repo}/pulls/{issue['number']}", False)
    head = pr["head"]
    number = re.fullmatch(re.escape(BRANCH_PREFIX) + r"(\d+)", head["ref"])
    # a fork may name its branch like ours
    if not number or pr["state"] != "open" or (head.get("repo") or {}).get("full_name") != repo:
        return None
    return int(number[1]), pr["number"]


def pick(api: Api, repo: str, owner: str, event_name: str, event: dict[str, Any]) -> Job | None:
    sender = event["sender"]["login"]
    if sender != owner and not (event_name == "workflow_dispatch" and sender == ACTIONS_BOT):
        return None
    if event_name == "workflow_dispatch":
        found = dispatched(api, repo, owner, event)
    elif event_name == "issues" and event["action"] == "labeled":
        found = labelled(api, repo, owner, event)
    elif event_name == "issue_comment" and event["action"] == "created":
        found = commented(api, repo, owner, event)
    else:
        return None
    if found is None:
        return None
    issue, pr = found
    labels = {label["name"] for label in api(f"repos/{repo}/issues/{issue}/labels", False)}
    return Job(issue, pr, OPUS if OPUS_LABEL in labels else SONNET)


def outputs(job: Job | None) -> str:
    values = (
        {"issue": job.issue, "pr": job.pr or "", "model": job.model}
        if job
        else dict.fromkeys(("issue", "pr", "model"), "")
    )
    return "".join(f"{name}={value}\n" for name, value in values.items())


def main() -> None:
    job = pick(
        gh_api,
        repo=os.environ["REPO"],
        owner=os.environ["OWNER"],
        event_name=os.environ["GITHUB_EVENT_NAME"],
        event=json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text()),
    )
    text = outputs(job)
    print(text)
    with Path(os.environ["GITHUB_OUTPUT"]).open("a") as handle:
        handle.write(text)


if __name__ == "__main__":
    main()
