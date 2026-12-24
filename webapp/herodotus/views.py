from typing import Any, cast

from django.db import models
from django.db.models import F, FilteredRelation, IntegerField, Q, QuerySet, Value
from django.db.models.functions import Coalesce
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, render
from pydantic import ValidationError
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError as DRFValidationError
from rest_framework.filters import OrderingFilter
from rest_framework.request import Request
from rest_framework.response import Response

from .models import Canvas, CanvasSavedSearch, Event, EventCanvasOption, SavedSearch, SearchableQuerySet
from .schemas import EventsSearchParams
from .serializers import CanvasSerializer, EventSerializer, SavedSearchSerializer


class EventViewSet(viewsets.ModelViewSet[Event]):
    """
    ViewSet for managing historical events.

    Supports:
    - CRUD operations
    - Date range filtering via query parameters
    - Text search by title via 'search' query parameter
    - Ordering by timestamp fields
    - Pagination
    """

    queryset = Event.objects.all()
    serializer_class = EventSerializer
    filter_backends = [OrderingFilter]
    ordering = ["start_timestamp"]

    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        """
        List events with optional date range filtering, search, and validation.
        Returns 400 error for invalid query parameters.
        """

        query_params = self._parse_query_params(request.query_params)
        query = Event.search.get_queryset()

        if query_params.canvas_id:
            combined = self.compile_saved_search_queries(query_params)
            query = query.none() if combined is None else combined
        else:
            query = query.with_query_params(query_params)

        # Apply pagination and serialization
        page = self.paginate_queryset(query)
        if page is not None:
            serializer = self.get_serializer(page, many=True)
            return self.get_paginated_response(serializer.data)

        serializer = self.get_serializer(query, many=True)
        return Response(serializer.data)

    def _parse_query_params(self, params: dict[str, str]) -> EventsSearchParams:
        start_date_param = params.get("start_date")
        end_date_param = params.get("end_date")
        min_duration_minutes = params.get("min_duration_min")
        search_param = params.get("search")
        canvas_id_param = params.get("canvas_id")

        # Validate query parameters
        try:
            return EventsSearchParams(
                start_date=start_date_param,  # type: ignore[arg-type]
                end_date=end_date_param,  # type: ignore[arg-type]
                min_duration=min_duration_minutes,  # type: ignore[arg-type]
                search_query=search_param,
                canvas_id=canvas_id_param,  # type: ignore[arg-type]
            )
        except ValidationError as e:
            error_details = {}
            for error in e.errors():
                field_name = error["loc"][0] if error["loc"] else "non_field_errors"
                error_details[field_name] = [error["msg"]]
            raise DRFValidationError(error_details) from None  # type: ignore

    def compile_saved_search_queries(self, query_params: EventsSearchParams) -> SearchableQuerySet | None:
        canvas = get_object_or_404(Canvas, pk=query_params.canvas_id)

        if not canvas.saved_searches.exists():  # pyright: ignore[reportAttributeAccessIssue]
            return None

        to_combine = []
        for saved_search in canvas.get_saved_searches_ordered():
            event_query = build_event_query_from_saved_search(saved_search, canvas.pk)
            event_query = event_query.with_query_params(query_params)
            to_combine.append(event_query)

        combined_queryset = Event.search.none().union(*to_combine).order_by("start_timestamp")
        return cast(SearchableQuerySet, combined_queryset)

    @action(detail=True, methods=["post"], url_path="canvas/(?P<canvas_id>[^/.]+)/set-rendering-type")
    def set_rendering_type(self, request: Request, pk: str | None = None, canvas_id: str | None = None) -> Response:
        """
        Set the rendering type for an event on a specific canvas.
        Creates or updates EventCanvasOption record.
        """
        event = self.get_object()
        canvas = get_object_or_404(Canvas, pk=canvas_id)

        rendering_type = request.data.get("rendering_type") if isinstance(request.data, dict) else None
        if rendering_type not in [EventCanvasOption.RENDERING_TYPE_EVENT, EventCanvasOption.RENDERING_TYPE_MARKER]:
            return Response(
                {"detail": "Invalid rendering_type. Must be 'event' or 'marker'."}, status=status.HTTP_400_BAD_REQUEST
            )

        # If setting to 'event', delete any existing option (default behavior)
        if rendering_type == EventCanvasOption.RENDERING_TYPE_EVENT:
            EventCanvasOption.objects.filter(canvas=canvas, event=event).delete()
            return Response({"detail": "Rendering type set to 'event' (default)"})

        # If setting to 'marker', create or update the option
        option, created = EventCanvasOption.objects.get_or_create(
            canvas=canvas, event=event, defaults={"rendering_type": rendering_type}
        )

        if not created:
            option.rendering_type = rendering_type
            option.save()

        action_word = "created" if created else "updated"
        return Response({"detail": f"Rendering type {action_word} successfully"})

    @action(detail=True, methods=["delete"], url_path="canvas/(?P<canvas_id>[^/.]+)/remove-rendering-type")
    def remove_rendering_type(self, request: Request, pk: str | None = None, canvas_id: str | None = None) -> Response:
        """
        Remove custom rendering type for an event on a specific canvas.
        Deletes EventCanvasOption record, reverting to default 'event' rendering.
        """
        event = self.get_object()
        canvas = get_object_or_404(Canvas, pk=canvas_id)

        deleted_count, _ = EventCanvasOption.objects.filter(canvas=canvas, event=event).delete()

        if deleted_count == 0:
            return Response(
                {"detail": "No custom rendering type was set for this event on this canvas"},
                status=status.HTTP_404_NOT_FOUND,
            )

        return Response({"detail": "Custom rendering type removed, reverted to default 'event' rendering"})


def build_event_query_from_saved_search(saved_search: SavedSearch, canvas_id: int) -> SearchableQuerySet:
    base_queryset = (
        Event.search.get_queryset()
        .annotate(
            rendering_option=FilteredRelation("eventcanvasoption", condition=Q(eventcanvasoption__canvas_id=canvas_id))
        )
        .annotate(
            saved_search_id=Value(saved_search.pk, output_field=IntegerField()),
            rendering_type=Coalesce(
                F("rendering_option__rendering_type"), Value(EventCanvasOption.RENDERING_TYPE_EVENT)
            ),
        )
    )

    queryset = base_queryset.search_query(saved_search.query)

    # reset subquery ordering since sqlite does not support that
    return queryset.order_by()


class CanvasViewSet(viewsets.ModelViewSet[Canvas]):
    """
    ViewSet for managing canvases.

    Supports:
    - CRUD operations
    - Ordering by created_at
    - Pagination
    """

    queryset = Canvas.objects.prefetch_related("canvassavedsearch_set__saved_search__canvases")
    serializer_class = CanvasSerializer
    filter_backends = [OrderingFilter]
    ordering_fields = ["created_at", "updated_at", "name"]
    ordering = ["-created_at"]


class SavedSearchViewSet(viewsets.ModelViewSet[SavedSearch]):
    """
    ViewSet for managing saved searches.

    Supports:
    - CRUD operations
    - Filtering by canvas
    - Ordering by created_at
    - Pagination
    """

    queryset = SavedSearch.objects.all()
    serializer_class = SavedSearchSerializer
    filter_backends = [OrderingFilter]
    ordering_fields = ["created_at", "updated_at", "name"]
    ordering = ["-created_at"]

    def get_queryset(self) -> QuerySet[SavedSearch]:
        """
        Filter saved searches by canvas if provided, otherwise return all saved searches.
        When filtering by canvas, order by the M2M relationship order field.
        When not filtering, order by name alphabetically.
        """
        queryset = SavedSearch.objects.prefetch_related("canvases")
        canvas_id = self.request.query_params.get("canvas")

        if canvas_id:
            # Filter by canvas and order by M2M intermediate table order field
            queryset = queryset.filter(canvases__id=int(canvas_id)).order_by("canvassavedsearch__order")
        else:
            # Return all saved searches ordered by name
            queryset = queryset.order_by("name")

        return queryset

    @action(detail=True, methods=["post"], url_path="canvas/(?P<canvas_id>[^/.]+)/connect")
    def connect_to_canvas(self, request: Request, pk: str | None = None, canvas_id: str | None = None) -> Response:
        """
        Connect a saved search to a canvas.
        Creates M2M relationship through intermediate table with order.
        """
        saved_search = self.get_object()
        canvas = get_object_or_404(Canvas, pk=canvas_id)

        # Check if connection already exists
        if CanvasSavedSearch.objects.filter(canvas=canvas, saved_search=saved_search).exists():
            return Response(
                {"detail": "Saved search is already connected to this canvas"}, status=status.HTTP_400_BAD_REQUEST
            )

        # Find the next order value for this canvas
        max_order = CanvasSavedSearch.objects.filter(canvas=canvas).aggregate(max_order=models.Max("order"))[
            "max_order"
        ]
        next_order = (max_order or 0) + 1

        # Create the connection
        CanvasSavedSearch.objects.create(canvas=canvas, saved_search=saved_search, order=next_order)

        return Response({"detail": "Saved search connected to canvas successfully"})

    @action(detail=True, methods=["delete"], url_path="canvas/(?P<canvas_id>[^/.]+)/disconnect")
    def disconnect_from_canvas(self, request: Request, pk: str | None = None, canvas_id: str | None = None) -> Response:
        """
        Disconnect a saved search from a canvas.
        Removes M2M relationship through intermediate table.
        """
        saved_search = self.get_object()
        canvas = get_object_or_404(Canvas, pk=canvas_id)

        # Find and delete the connection
        connection = CanvasSavedSearch.objects.filter(canvas=canvas, saved_search=saved_search).first()

        if not connection:
            return Response(
                {"detail": "Saved search is not connected to this canvas"}, status=status.HTTP_400_BAD_REQUEST
            )

        connection.delete()

        return Response({"detail": "Saved search disconnected from canvas successfully"})


def get_or_create_default_canvas() -> Canvas:
    """
    Get the most recently updated canvas or create one if none exist.
    For single-user application - finds canvas with most recent SavedSearch update.
    """
    # Try to find the most recently updated canvas based on its saved searches
    annotated_canvas = (
        Canvas.objects.prefetch_related("saved_searches")
        .annotate(latest_search_update=models.Max("saved_searches__updated_at"))
        .order_by("-latest_search_update")
        .first()
    )

    if annotated_canvas:
        # Get the plain Canvas object without annotations
        return Canvas.objects.get(pk=annotated_canvas.pk)

    # No canvases exist - create default canvas with empty search
    canvas = Canvas.objects.create(name="Default Canvas")
    saved_search = SavedSearch.objects.create(name="All Events", query="")
    # Create the M2M relationship through the intermediate table
    CanvasSavedSearch.objects.create(canvas=canvas, saved_search=saved_search, order=1)

    return canvas


def timeline_view(request: HttpRequest) -> HttpResponse:
    """
    Main timeline view that serves the frontend application.
    """
    # Get or create default canvas for single-user application
    default_canvas = get_or_create_default_canvas()

    return render(request, "herodotus/timeline.html", {"default_canvas_id": default_canvas.pk})
