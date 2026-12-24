"""Events, canvases and saved searches: the models, the serializer and the API the page calls."""

from datetime import datetime, timedelta
from unittest import skip

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from herodotus.datetime_ext import HistoricalDateTime
from herodotus.models import Canvas, CanvasSavedSearch, Event, SavedSearch
from herodotus.serializers import EventSerializer


class EventModelTests(TestCase):
    """Test cases for Event model"""

    def setUp(self) -> None:
        now = datetime.now()
        self.start_time = HistoricalDateTime.from_datetime(now)
        self.end_time = HistoricalDateTime.from_datetime(now + timedelta(hours=2))

    def test_event_creation(self) -> None:
        """Test creating a valid event"""
        event = Event.objects.create(
            title="Test Event",
            description="A test event",
            start_timestamp_iso=self.start_time.to_iso(),
            end_timestamp_iso=self.end_time.to_iso(),
        )
        self.assertEqual(event.title, "Test Event")
        self.assertEqual(event.description, "A test event")
        self.assertEqual(event.start_timestamp_iso, self.start_time.to_iso())
        self.assertEqual(event.end_timestamp_iso, self.end_time.to_iso())
        self.assertIsNotNone(event.start_timestamp)
        self.assertIsNotNone(event.end_timestamp)
        self.assertIsNotNone(event.created_at)
        self.assertIsNotNone(event.updated_at)

    def test_event_str_representation(self) -> None:
        """Test string representation of event"""
        event = Event.objects.create(
            title="Historical Event",
            start_timestamp_iso=self.start_time.to_iso(),
            end_timestamp_iso=self.end_time.to_iso(),
        )
        expected_str = f"Historical Event ({self.start_time.to_iso()})"
        self.assertEqual(str(event), expected_str)

    def test_event_ordering(self) -> None:
        """Test events are ordered by start_timestamp"""
        event1 = Event.objects.create(
            title="Event 1",
            start_timestamp_iso=(self.start_time + timedelta(days=1)).to_iso(),
            end_timestamp_iso=(self.end_time + timedelta(days=1)).to_iso(),
        )
        event2 = Event.objects.create(
            title="Event 2",
            start_timestamp_iso=self.start_time.to_iso(),
            end_timestamp_iso=self.end_time.to_iso(),
        )

        events = Event.objects.all()
        self.assertEqual(events[0], event2)  # Earlier event first
        self.assertEqual(events[1], event1)

    def test_event_clean_validation_valid(self) -> None:
        """Test clean method with valid timestamps"""
        event = Event(
            title="Valid Event",
            start_timestamp_iso=self.start_time.to_iso(),
            end_timestamp_iso=self.end_time.to_iso(),
            start_timestamp=self.start_time.key,
            end_timestamp=self.end_time.key,
        )
        try:
            event.clean()
        except ValidationError:
            self.fail("clean() raised ValidationError unexpectedly!")

    def test_event_clean_validation_invalid(self) -> None:
        """Test clean method with invalid timestamps (start > end)"""
        event = Event(
            title="Invalid Event",
            start_timestamp_iso=self.end_time.to_iso(),
            end_timestamp=self.start_time.to_iso(),
        )
        with self.assertRaises(ValidationError):
            event.clean()

    def test_event_blank_description(self) -> None:
        """Test event with blank description"""
        event = Event.objects.create(
            title="No Description",
            start_timestamp_iso=self.start_time.to_iso(),
            end_timestamp_iso=self.end_time.to_iso(),
        )
        self.assertEqual(event.description, "")


class EventTypeTests(TestCase):
    def test_an_unknown_type_is_refused(self) -> None:
        with self.assertRaisesMessage(ValidationError, "Unknown event type: background"):
            Event.objects.create(
                title="War", event_type="background", start_timestamp_iso="1914", end_timestamp_iso="1918"
            )


class EventSerializerTests(TestCase):
    """Test cases for Event serializer"""

    def setUp(self) -> None:
        now = datetime.now()
        self.start_time = HistoricalDateTime.from_datetime(now)
        self.end_time = self.start_time + timedelta(hours=2)

    def test_valid_serializer(self) -> None:
        """Test serializer with valid data"""
        data = {
            "title": "Test Event",
            "description": "A test event",
            "start_timestamp_iso": self.start_time.to_iso(),
            "end_timestamp_iso": self.end_time.to_iso(),
        }
        serializer = EventSerializer(data=data)
        self.assertTrue(serializer.is_valid())

    def test_invalid_timestamps(self) -> None:
        """Test serializer with invalid timestamps (start > end)"""
        data = {
            "title": "Invalid Event",
            "start_timestamp_iso": self.end_time.to_iso(),
            "end_timestamp_iso": self.start_time.to_iso(),
        }
        serializer = EventSerializer(data=data)
        self.assertFalse(serializer.is_valid())
        self.assertIn("Start timestamp must be before end timestamp", str(serializer.errors))

    def test_empty_title_validation(self) -> None:
        """Test serializer with empty title"""
        data = {
            "title": "   ",  # Whitespace only
            "start_timestamp_iso": self.start_time.to_iso(),
            "end_timestamp_iso": self.end_time.to_iso(),
        }
        serializer = EventSerializer(data=data)
        self.assertFalse(serializer.is_valid())
        self.assertIn("title", serializer.errors)

    def test_title_stripping(self) -> None:
        """Test that title whitespace is stripped"""
        data = {
            "title": "  Test Event  ",
            "start_timestamp_iso": self.start_time.to_iso(),
            "end_timestamp_iso": self.end_time.to_iso(),
        }
        serializer = EventSerializer(data=data)
        self.assertTrue(serializer.is_valid())
        self.assertEqual(serializer.validated_data["title"], "Test Event")


class EventAPITests(APITestCase):
    """Test cases for Event API endpoints"""

    def setUp(self) -> None:
        self.client.force_login(User.objects.create_superuser("owner", password="pw"))

        now = datetime.now()
        self.start_time = HistoricalDateTime.from_datetime(now)
        self.end_time = HistoricalDateTime.from_datetime(now + timedelta(hours=2))

        # Create test events
        self.event1 = Event.objects.create(
            title="Event 1",
            description="First event",
            start_timestamp_iso=self.start_time.to_iso(),
            end_timestamp_iso=self.end_time.to_iso(),
        )
        self.event2 = Event.objects.create(
            title="Event 2",
            description="Second event",
            start_timestamp_iso=(self.start_time + timedelta(days=1)).to_iso(),
            end_timestamp_iso=(self.end_time + timedelta(days=1)).to_iso(),
        )

    def test_list_events(self) -> None:
        """Test retrieving list of events"""
        url = reverse("herodotus:event-list")
        response = self.client.get(url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data["results"]), 2)

    def test_create_event(self) -> None:
        """Test creating a new event"""
        url = reverse("herodotus:event-list")
        data = {
            "title": "New Event",
            "description": "A newly created event",
            "start_timestamp_iso": (self.start_time + timedelta(days=2)).to_iso(),
            "end_timestamp_iso": (self.end_time + timedelta(days=2)).to_iso(),
        }
        response = self.client.post(url, data, format="json")
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(Event.objects.count(), 3)
        new_event = Event.objects.get(title="New Event")
        self.assertEqual(new_event.description, "A newly created event")

    def test_retrieve_event(self) -> None:
        """Test retrieving a specific event"""
        url = reverse("herodotus:event-detail", kwargs={"pk": self.event1.pk})
        response = self.client.get(url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["title"], "Event 1")

    def test_update_event(self) -> None:
        """Test updating an event"""
        url = reverse("herodotus:event-detail", kwargs={"pk": self.event1.pk})
        data = {
            "title": "Updated Event 1",
            "description": "Updated description",
            "start_timestamp_iso": self.event1.start_timestamp_iso,
            "end_timestamp_iso": self.event1.end_timestamp_iso,
        }
        response = self.client.put(url, data, format="json")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.event1.refresh_from_db()
        self.assertEqual(self.event1.title, "Updated Event 1")

    def test_delete_event(self) -> None:
        """Test deleting an event"""
        url = reverse("herodotus:event-detail", kwargs={"pk": self.event1.pk})
        response = self.client.delete(url)
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        self.assertEqual(Event.objects.count(), 1)

    def test_date_range_filtering(self) -> None:
        """Test filtering events by date range"""
        url = reverse("herodotus:event-list")

        # Create a specific test event for this test to avoid timezone issues
        test_start = timezone.make_aware(datetime(2023, 1, 15, 10, 0))
        test_end = timezone.make_aware(datetime(2023, 1, 15, 12, 0))
        test_event = Event.objects.create(
            title="Test Range Event",
            start_timestamp_iso=HistoricalDateTime.from_datetime(test_start).to_iso(),
            end_timestamp_iso=HistoricalDateTime.from_datetime(test_end).to_iso(),
        )

        # Filter to get events that start before or on 2023-01-16 (day after)
        # This should capture our event which starts on 2023-01-15
        response = self.client.get(
            url,
            {
                "start_date": "2023-01-15",
                "end_date": "2023-01-16",  # Day after to capture the event
            },
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)

        # Should find the test event
        test_results = [r for r in response.data["results"] if r["title"] == "Test Range Event"]
        self.assertEqual(len(test_results), 1)

        # Clean up
        test_event.delete()

    def test_date_range_filtering_with_datetime(self) -> None:
        """Test filtering with datetime format"""
        url = reverse("herodotus:event-list")

        # Use datetime format
        start_datetime = self.start_time.to_iso()
        end_datetime = self.end_time.to_iso()

        response = self.client.get(url, {"start_date": start_datetime, "end_date": end_datetime})
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data["results"]), 1)

    def test_ordering(self) -> None:
        """Test event ordering by start_timestamp"""
        url = reverse("herodotus:event-list")
        response = self.client.get(url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)

        results = response.data["results"]
        self.assertEqual(results[0]["title"], "Event 1")  # Earlier event first
        self.assertEqual(results[1]["title"], "Event 2")

    def test_pagination(self) -> None:
        """Test API pagination"""
        # Create many events to test pagination
        for i in range(500):  # More than default page size (50)
            Event.objects.create(
                title=f"Event {i + 3}",
                start_timestamp_iso=(self.start_time + timedelta(days=i + 2)).to_iso(),
                end_timestamp_iso=(self.end_time + timedelta(days=i + 2)).to_iso(),
            )

        url = reverse("herodotus:event-list")
        response = self.client.get(url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)

        # Should have pagination info
        self.assertIn("count", response.data)
        self.assertIn("next", response.data)
        self.assertEqual(len(response.data["results"]), 200)  # Default page size

    def test_invalid_date_format(self) -> None:
        """Test that invalid date formats are handled gracefully"""
        url = reverse("herodotus:event-list")
        response = self.client.get(
            url,
            {
                "start_date": "invalid-date",
                "end_date": "2024-13-40",  # Invalid date
            },
        )
        # Should not crash, should return 400 BadRequest
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_create_event_validation_error(self) -> None:
        """Test creating event with validation errors"""
        url = reverse("herodotus:event-list")
        data = {
            "title": "",  # Empty title
            "start_timestamp_iso": self.end_time.to_iso(),  # Start after end
            "end_timestamp_iso": self.start_time.to_iso(),
        }
        response = self.client.post(url, data, format="json")
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("title", response.data)

    @skip("ordering is not implemented in the API")
    def test_ordering_parameter(self) -> None:
        """Test custom ordering via query parameter"""
        url = reverse("herodotus:event-list")
        response = self.client.get(url, {"ordering": "-start_timestamp"})
        self.assertEqual(response.status_code, status.HTTP_200_OK)

        results = response.data["results"]
        self.assertEqual(results[0]["title"], "Event 2")  # Later event first
        self.assertEqual(results[1]["title"], "Event 1")


class CanvasAPITests(APITestCase):
    """Test cases for Canvas API endpoints with saved searches"""

    def setUp(self) -> None:
        self.client.force_login(User.objects.create_superuser("owner", password="pw"))

    def test_canvas_retrieve_with_saved_searches(self) -> None:
        """Test retrieving a canvas includes its saved searches"""
        # Create a canvas
        canvas = Canvas.objects.create(name="Test Canvas")

        # Create some saved searches and link them to the canvas through the intermediate table
        saved_search_1 = SavedSearch.objects.create(name="Search 1", query={"title": "Battle"})
        saved_search_2 = SavedSearch.objects.create(
            name="Search 2", query={"date_range": {"start": "1000", "end": "2000"}}
        )

        # Create M2M relationships through intermediate table

        CanvasSavedSearch.objects.create(canvas=canvas, saved_search=saved_search_1, order=1)
        CanvasSavedSearch.objects.create(canvas=canvas, saved_search=saved_search_2, order=2)

        # Create another canvas with no saved searches
        other_canvas = Canvas.objects.create(name="Empty Canvas")

        # Retrieve the canvas via API
        url = reverse("herodotus:canvas-detail", kwargs={"pk": canvas.pk})
        response = self.client.get(url)

        # Verify response
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["name"], "Test Canvas")
        self.assertEqual(response.data["id"], canvas.pk)

        # Verify saved searches are included
        self.assertIn("saved_searches", response.data)
        self.assertEqual(len(response.data["saved_searches"]), 2)

        # Verify saved search data
        search_names = [s["name"] for s in response.data["saved_searches"]]
        self.assertIn("Search 1", search_names)
        self.assertIn("Search 2", search_names)

        # Verify query data is preserved
        search_1_data = next(s for s in response.data["saved_searches"] if s["name"] == "Search 1")
        self.assertEqual(search_1_data["query"], {"title": "Battle"})

        # Each canvas has an order of its own
        CanvasSavedSearch.objects.create(canvas=other_canvas, saved_search=saved_search_2, order=1)
        CanvasSavedSearch.objects.create(canvas=other_canvas, saved_search=saved_search_1, order=2)
        listed = {row["name"]: row for row in self.client.get(reverse("herodotus:canvas-list")).data["results"]}
        orders = {name: [search["name"] for search in row["saved_searches"]] for name, row in listed.items()}
        self.assertEqual(orders, {"Test Canvas": ["Search 1", "Search 2"], "Empty Canvas": ["Search 2", "Search 1"]})
        self.assertEqual(listed["Empty Canvas"]["saved_searches"][0]["canvases"], [canvas.pk, other_canvas.pk])
        other_canvas.canvassavedsearch_set.all().delete()

        # Test canvas with no saved searches
        url = reverse("herodotus:canvas-detail", kwargs={"pk": other_canvas.pk})
        response = self.client.get(url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data["saved_searches"]), 0)


class SavedSearchConnectionAPITests(APITestCase):
    """Test cases for SavedSearch connection/disconnection API endpoints"""

    def setUp(self) -> None:
        self.client.force_login(User.objects.create_superuser("owner", password="pw"))

        # Create test canvas and saved searches
        self.canvas1 = Canvas.objects.create(name="Canvas 1")
        self.canvas2 = Canvas.objects.create(name="Canvas 2")

        self.saved_search1 = SavedSearch.objects.create(name="Search 1", query="battle")
        self.saved_search2 = SavedSearch.objects.create(name="Search 2", query="war")

        # Initially connect search1 to canvas1

        CanvasSavedSearch.objects.create(canvas=self.canvas1, saved_search=self.saved_search1, order=1)

    def test_connect_saved_search_to_canvas(self) -> None:
        """Test connecting a saved search to a canvas"""
        url = f"/herodotus/api/saved-searches/{self.saved_search2.pk}/canvas/{self.canvas1.pk}/connect/"

        response = self.client.post(url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIn("connected to canvas successfully", response.data["detail"])

        # Verify the connection was created

        connection = CanvasSavedSearch.objects.filter(canvas=self.canvas1, saved_search=self.saved_search2).first()
        self.assertIsNotNone(connection)
        if connection:
            self.assertEqual(connection.order, 2)  # Should be second search

    def test_connect_already_connected_search(self) -> None:
        """Test connecting a saved search that's already connected"""
        url = f"/herodotus/api/saved-searches/{self.saved_search1.pk}/canvas/{self.canvas1.pk}/connect/"

        response = self.client.post(url)
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("already connected", response.data["detail"])

    def test_disconnect_saved_search_from_canvas(self) -> None:
        """Test disconnecting a saved search from a canvas"""
        url = f"/herodotus/api/saved-searches/{self.saved_search1.pk}/canvas/{self.canvas1.pk}/disconnect/"

        response = self.client.delete(url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIn("disconnected from canvas successfully", response.data["detail"])

        # Verify the connection was removed

        connection = CanvasSavedSearch.objects.filter(canvas=self.canvas1, saved_search=self.saved_search1).first()
        self.assertIsNone(connection)

    def test_disconnect_unconnected_search(self) -> None:
        """Test disconnecting a saved search that's not connected"""
        url = f"/herodotus/api/saved-searches/{self.saved_search2.pk}/canvas/{self.canvas1.pk}/disconnect/"

        response = self.client.delete(url)
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("not connected", response.data["detail"])

    def test_connect_with_invalid_canvas(self) -> None:
        """Test connecting to a non-existent canvas"""
        url = f"/herodotus/api/saved-searches/{self.saved_search1.pk}/canvas/999/connect/"

        response = self.client.post(url)
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_connect_with_invalid_saved_search(self) -> None:
        """Test connecting a non-existent saved search"""
        url = f"/herodotus/api/saved-searches/999/canvas/{self.canvas1.pk}/connect/"

        response = self.client.post(url)
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_saved_searches_endpoint_with_canvas_filter(self) -> None:
        """Test that the saved-searches endpoint filters by canvas when provided"""
        url = f"/herodotus/api/saved-searches/?canvas={self.canvas1.pk}"

        response = self.client.get(url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)

        # Should return only searches connected to canvas1
        results = response.data["results"]
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["name"], "Search 1")
