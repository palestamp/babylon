"""How the admin words times, statuses and results of task runs."""

import re
from datetime import datetime

from django.tasks import TaskResultStatus
from django.utils import timezone
from django.utils.html import format_html
from django.utils.safestring import SafeString

STATUSES = {
    TaskResultStatus.SUCCESSFUL: "OK",
    TaskResultStatus.FAILED: "Failed",
    TaskResultStatus.RUNNING: "Running",
    TaskResultStatus.READY: "Waiting",
}
_MODULE_PATH = re.compile(r"^(?:\w+\.)+(?=\w+(?::|$))")


def when(moment: datetime, year: bool = False) -> str:
    """A local time, such as "Wed 30 Dec 03:00"; the pages of one thing add the year."""
    local = timezone.localtime(moment)
    return f"{local:%a %-d %b %Y %H:%M}" if year else f"{local:%a %-d %b %H:%M}"


def age(since: datetime, now: datetime) -> str:
    minutes = int((now - since).total_seconds() // 60)
    if minutes < 1:
        return "less than a minute"
    if minutes < 120:
        return f"{minutes} min"
    return f"{minutes // 60} h" if minutes < 48 * 60 else f"{minutes // (24 * 60)} days"


def status_word(status: str) -> SafeString:
    """The status in words; a failure stands out."""
    word = STATUSES.get(TaskResultStatus(status), status)
    if status == TaskResultStatus.FAILED:
        return format_html('<strong class="task-failed">{}</strong>', word)
    return format_html("{}", word)


def result_line(return_value: object, traceback: str) -> str:
    """One line: what a run returned, or how it failed (without the exception's module)."""
    lines = traceback.strip().splitlines()
    if lines:
        return _MODULE_PATH.sub("", lines[-1])
    if isinstance(return_value, dict) and "warnings" in return_value:  # a task with a page waiting on it
        return "; ".join(map(str, return_value["warnings"])) or "Done"
    return "–" if return_value is None else str(return_value)
