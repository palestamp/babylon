import logging

from django.http import HttpRequest, HttpResponse
from django.shortcuts import render
from django.views.decorators.http import require_http_methods

from ..services.notifications import NotificationReader

logger = logging.getLogger(__name__)


@require_http_methods(["GET"])
def notifications(request: HttpRequest, stream_id: str) -> HttpResponse:
    reader = NotificationReader(stream_id=stream_id)
    notifications = reader.read()

    return render(
        request,
        "library/partials/notification_new_book_progress.html",
        {
            "notifications": notifications,
            "notification_channel_id": stream_id,
        },
    )
