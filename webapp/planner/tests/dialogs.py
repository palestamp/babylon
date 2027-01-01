"""Reading the data a page carries for its scripts: the week's dialog, and the steps of a project's page."""

import json
import re
from typing import Any


def _data(page: str, name: str) -> dict[str, dict[str, Any]]:
    found = re.search(rf'<script id="{name}" type="application/json">(.*?)</script>', page, re.DOTALL)
    assert found is not None, f"no {name} on this page"
    data: dict[str, dict[str, Any]] = json.loads(found[1])
    return data


def dialogs(page: str) -> dict[str, dict[str, Any]]:
    """What the week's dialog shows, by the id of each block."""
    return _data(page, "week-dialogs")


def week_steps(page: str) -> list[dict[str, Any]]:
    """What that dialog shows of steps, a block each."""
    return [item["step"] for item in dialogs(page).values() if "step" in item]


def step_panels(page: str) -> list[dict[str, Any]]:
    """What a project's page shows of its steps once they are opened, in their order."""
    return list(_data(page, "step-panels").values())
