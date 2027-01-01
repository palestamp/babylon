"""Keep the owner's project board and the loop in step.

    considered   Claude commented on the issue: its card goes from To-do to Considering
    started      a run began: Working on
    stopped      a run ended without a pull request: back to Considering, so that moving the card again tries again
    watch        start a run, with the larger model, for each card the owner moved to Working on

GitHub tells no workflow that a card was moved, so `claude-board.yaml` runs `watch` every few minutes. The label
`claude-working` says that a card in Working on has had its run; it comes off when the card leaves that column.

Reads `REPO`, `OWNER`, `ISSUE` (not for `watch`), `GH_TOKEN` (the workflow's: labels, starting a run) and
`PROJECT_TOKEN` (the owner's, for the board alone: no other kind of token reaches a user's project). Without
`PROJECT_TOKEN` there is no board, and nothing happens.
"""

import json
import os
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

from .marks import (
    BOARD_NUMBER,
    BRANCH_PREFIX,
    CONSIDERING,
    OPUS_LABEL,
    TODO,
    WORKING,
    WORKING_LABEL,
)
from .publish import Shell, shell

WORKFLOW = "claude-work.yaml"

PROJECT = """
query($owner: String!, $number: Int!) {
  user(login: $owner) { projectV2(number: $number) {
    id
    field(name: "Status") { ... on ProjectV2SingleSelectField { id options { id name } } }
  } }
}"""
CARDS = """
query($project: ID!, $after: String) {
  node(id: $project) { ... on ProjectV2 { items(first: 100, after: $after) {
    pageInfo { hasNextPage endCursor }
    nodes {
      fieldValueByName(name: "Status") { ... on ProjectV2ItemFieldSingleSelectValue { name } }
      content { ... on Issue {
        number state author { login } repository { nameWithOwner } labels(first: 50) { nodes { name } }
      } }
    }
  } } }
}"""
# an issue that is on the board already keeps its card, which is what comes back
ADD = """
mutation($project: ID!, $issue: ID!) {
  addProjectV2ItemById(input: {projectId: $project, contentId: $issue}) { item {
    id
    fieldValueByName(name: "Status") { ... on ProjectV2ItemFieldSingleSelectValue { name } }
  } }
}"""
MOVE = """
mutation($project: ID!, $card: ID!, $field: ID!, $column: String!) {
  updateProjectV2ItemFieldValue(
    input: {projectId: $project, itemId: $card, fieldId: $field, value: {singleSelectOptionId: $column}}
  ) { clientMutationId }
}"""


def column(card: dict[str, Any]) -> str | None:
    return (card.get("fieldValueByName") or {}).get("name")


@dataclass(frozen=True)
class Board:
    repo: str
    owner: str
    sh: Shell  # its `bot` is the board's token

    def _ask(self, query: str, **values: str | int) -> Any:
        fields = [f"{'-F' if isinstance(value, int) else '-f'}{name}={value}" for name, value in values.items()]
        answer = self.sh("gh", "api", "graphql", f"-fquery={query}", *fields, bot=True).stdout
        return json.loads(answer)["data"]

    def _project(self) -> dict[str, Any]:
        project = self._ask(PROJECT, owner=self.owner, number=BOARD_NUMBER)["user"]["projectV2"]
        found = {option["name"] for option in project["field"]["options"]}
        if missing := {TODO, CONSIDERING, WORKING} - found:
            raise SystemExit(f"The board has no column {', '.join(sorted(missing))}: see tools/claude_loop/marks.py")
        return dict(project)

    def _cards(self) -> Iterator[dict[str, Any]]:
        project, after = self._project()["id"], ""
        while True:
            page = self._ask(CARDS, project=project, **({"after": after} if after else {}))["node"]["items"]
            yield from page["nodes"]
            if not page["pageInfo"]["hasNextPage"]:
                return
            after = page["pageInfo"]["endCursor"]

    def _move(self, issue: int, to: str, only_from: tuple[str | None, ...]) -> bool:
        """Put the issue's card in a column, unless it is in one that is not listed. Whether it moved."""
        project = self._project()
        node = self.sh("gh", "api", f"repos/{self.repo}/issues/{issue}", "--jq", ".node_id").stdout.strip()
        card = self._ask(ADD, project=project["id"], issue=node)["addProjectV2ItemById"]["item"]
        if column(card) not in only_from:
            return False
        options = {option["name"]: option["id"] for option in project["field"]["options"]}
        self._ask(MOVE, project=project["id"], card=card["id"], field=project["field"]["id"], column=options[to])
        print(f"#{issue}: {column(card) or 'new card'} -> {to}")
        return True

    def _label(self, issue: int, *names: str) -> None:
        labels = [f"-flabels[]={name}" for name in names]
        self.sh("gh", "api", f"repos/{self.repo}/issues/{issue}/labels", *labels)

    def _unlabel(self, issue: int) -> None:
        path = f"repos/{self.repo}/issues/{issue}/labels/{WORKING_LABEL}"
        self.sh("gh", "api", "-X", "DELETE", path, check=False)  # it may not be there

    def _has_pull_request(self, issue: int) -> bool:
        head = f"{self.owner}:{BRANCH_PREFIX}{issue}"
        found = self.sh("gh", "api", f"repos/{self.repo}/pulls?state=open&head={head}", "--jq", "length")
        return int(found.stdout) > 0

    def considered(self, issue: int) -> None:
        self._move(issue, CONSIDERING, only_from=(None, TODO))

    def started(self, issue: int) -> None:
        self._move(issue, WORKING, only_from=(None, TODO, CONSIDERING))
        self._label(issue, WORKING_LABEL)

    def stopped(self, issue: int) -> None:
        if self._has_pull_request(issue):
            return  # it goes on there
        self._move(issue, CONSIDERING, only_from=(WORKING,))
        self._unlabel(issue)

    def watch(self) -> None:
        for card in self._cards():
            issue = card.get("content") or {}  # empty for a draft or a pull request
            if issue.get("state") != "OPEN" or issue["repository"]["nameWithOwner"] != self.repo:
                continue
            if (issue["author"] or {}).get("login") != self.owner:
                continue  # Claude only works on the owner's
            number, labels = issue["number"], {label["name"] for label in issue["labels"]["nodes"]}
            if column(card) != WORKING:
                if WORKING_LABEL in labels:
                    self._unlabel(number)
            elif WORKING_LABEL not in labels:
                self._start(number)

    def _start(self, issue: int) -> None:
        # before the run, which reads the model from the labels; a label a workflow puts on starts nothing by itself
        self._label(issue, OPUS_LABEL, WORKING_LABEL)
        if self._has_pull_request(issue):
            return  # an earlier run's: `@claude` on it goes on
        print(f"#{issue}: starting Claude")
        command = ("gh", "workflow", "run", WORKFLOW, f"--repo={self.repo}", "--ref=main", f"-fissue={issue}")
        if self.sh(*command, check=False).returncode:
            self._unlabel(issue)  # the next look tries again
            raise SystemExit(f"Could not start a run for #{issue}")


def main() -> None:
    if not os.environ.get("PROJECT_TOKEN"):
        print("No PROJECT_TOKEN: there is no board to keep (README, The feedback loop).")
        return
    sh = shell(os.environ["GH_TOKEN"], os.environ["PROJECT_TOKEN"])
    board = Board(repo=os.environ["REPO"], owner=os.environ["OWNER"], sh=sh)
    match sys.argv[1:]:
        case ["watch"]:
            board.watch()
        case ["considered"]:
            board.considered(int(os.environ["ISSUE"]))
        case ["started"]:
            board.started(int(os.environ["ISSUE"]))
        case ["stopped"]:
            board.stopped(int(os.environ["ISSUE"]))
        case _:
            raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
