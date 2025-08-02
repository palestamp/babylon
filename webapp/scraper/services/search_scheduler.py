from __future__ import annotations

import logging

from django.db.models import QuerySet

from ..models import SavedSearch

logger = logging.getLogger(__name__)


class SearchScheduler:
    """
    Service for managing search scheduling operations.
    """

    def get_due_searches(self) -> QuerySet[SavedSearch]:
        """
        Get all searches that are due for execution.

        Returns:
            QuerySet of SavedSearch instances ready for execution
        """
        return SavedSearch.due.all()
