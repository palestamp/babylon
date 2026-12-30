"""Reading the week's dialog data from a page."""

import json
import re
from typing import Any


def dialogs(page: str) -> dict[str, dict[str, Any]]:
    """What the week's dialog shows, by the id of each block."""
    found = re.search(r'<script id="week-dialogs" type="application/json">(.*?)</script>', page, re.DOTALL)
    assert found is not None, "not a week page"
    data: dict[str, dict[str, Any]] = json.loads(found[1])
    return data
