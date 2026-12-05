from django.http import HttpRequest

from .feedback import APPS, enabled


def feedback(request: HttpRequest) -> dict[str, str]:
    """`feedback_app` is `library` or `planner` on the pages that show the feedback box; absent elsewhere."""
    match = request.resolver_match
    if enabled() and match is not None and match.namespace in APPS:
        return {"feedback_app": match.namespace}
    return {}
