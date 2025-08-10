from django.shortcuts import render
from django.conf import settings
from rest_framework import viewsets
from rest_framework.permissions import IsAuthenticated
from rest_framework.filters import OrderingFilter
from rest_framework.response import Response
from rest_framework import status
from pydantic import ValidationError

from .models import Event
from .serializers import EventSerializer
from .schemas import DateRangeQueryParams


class EventViewSet(viewsets.ModelViewSet):
    """
    ViewSet for managing historical events.

    Supports:
    - CRUD operations
    - Date range filtering via query parameters
    - Ordering by timestamp fields
    - Pagination
    """

    queryset = Event.objects.all()
    serializer_class = EventSerializer
    permission_classes = [IsAuthenticated]
    filter_backends = [OrderingFilter]
    ordering_fields = ["start_timestamp", "end_timestamp", "created_at"]
    ordering = ["start_timestamp"]

    def get_queryset(self):
        """
        Optionally restricts the returned events by filtering against
        start_date and end_date query parameters for viewport queries.
        """
        start_date_param = self.request.query_params.get("start_date")
        end_date_param = self.request.query_params.get("end_date")

        # If no date filtering parameters are provided, return all events
        if not start_date_param and not end_date_param:
            return Event.objects.all()

        query_params = DateRangeQueryParams(
            start_date=start_date_param, end_date=end_date_param
        )
        query_params.validate_date_range()

        return Event.search.in_view(query_params.start_date, query_params.end_date)


def timeline_view(request):
    """
    Main timeline view that serves the frontend application.
    """
    context = {
        "debug": settings.DEBUG,
    }
    return render(request, "herodotus/timeline.html", context)
