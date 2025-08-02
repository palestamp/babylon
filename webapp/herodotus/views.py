from datetime import datetime
from django.utils.dateparse import parse_datetime, parse_date
from django.utils import timezone as django_timezone
from django.shortcuts import render
from django.conf import settings
from rest_framework import viewsets, status
from rest_framework.decorators import permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.filters import OrderingFilter

from .models import Event
from .serializers import EventSerializer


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
    ordering_fields = ['start_timestamp', 'end_timestamp', 'created_at']
    ordering = ['start_timestamp']

    def get_queryset(self):
        """
        Optionally restricts the returned events by filtering against
        start_date and end_date query parameters for viewport queries.
        """
        queryset = Event.objects.all()
        
        start_date = self.request.query_params.get('start_date')
        end_date = self.request.query_params.get('end_date')
        
        if start_date:
            # Parse start_date (supports YYYY-MM-DD and YYYY-MM-DD HH:MM)
            start_dt = self._parse_date_param(start_date)
            if start_dt:
                # Find events that end after the start_date (overlap with viewport)
                queryset = queryset.filter(end_timestamp__gte=start_dt)
        
        if end_date:
            # Parse end_date (supports YYYY-MM-DD and YYYY-MM-DD HH:MM)
            end_dt = self._parse_date_param(end_date)
            if end_dt:
                # Find events that start before the end_date (overlap with viewport)
                queryset = queryset.filter(start_timestamp__lte=end_dt)
        
        return queryset

    def _parse_date_param(self, date_str):
        """
        Parse date parameter supporting both YYYY-MM-DD and YYYY-MM-DD HH:MM formats.
        Returns datetime object or None if parsing fails.
        """
        if not date_str:
            return None
            
        try:
            # Try parsing as datetime first (YYYY-MM-DD HH:MM)
            dt = parse_datetime(date_str)
            if dt:
                return dt
                
            # Try parsing as date (YYYY-MM-DD)
            date_obj = parse_date(date_str)
            if date_obj:
                naive_dt = datetime.combine(date_obj, datetime.min.time())
                return django_timezone.make_aware(naive_dt)
        except (ValueError, TypeError):
            # Invalid date format, return None to skip filtering
            pass
            
        return None


def timeline_view(request):
    """
    Main timeline view that serves the frontend application.
    """
    context = {
        'debug': settings.DEBUG,
    }
    return render(request, 'herodotus/timeline.html', context)
