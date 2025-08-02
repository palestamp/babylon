from datetime import datetime, timedelta
from django.test import TestCase
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.urls import reverse
from rest_framework.test import APITestCase, APIClient
from rest_framework.authtoken.models import Token
from rest_framework import status
from django.utils import timezone

from .models import Event
from .serializers import EventSerializer


class EventModelTests(TestCase):
    """Test cases for Event model"""

    def setUp(self):
        self.start_time = timezone.now()
        self.end_time = self.start_time + timedelta(hours=2)

    def test_event_creation(self):
        """Test creating a valid event"""
        event = Event.objects.create(
            title="Test Event",
            description="A test event",
            start_timestamp=self.start_time,
            end_timestamp=self.end_time
        )
        self.assertEqual(event.title, "Test Event")
        self.assertEqual(event.description, "A test event")
        self.assertEqual(event.start_timestamp, self.start_time)
        self.assertEqual(event.end_timestamp, self.end_time)
        self.assertIsNotNone(event.created_at)
        self.assertIsNotNone(event.updated_at)

    def test_event_str_representation(self):
        """Test string representation of event"""
        event = Event.objects.create(
            title="Historical Event",
            start_timestamp=self.start_time,
            end_timestamp=self.end_time
        )
        expected_str = f"Historical Event ({self.start_time.date()})"
        self.assertEqual(str(event), expected_str)

    def test_event_ordering(self):
        """Test events are ordered by start_timestamp"""
        event1 = Event.objects.create(
            title="Event 1",
            start_timestamp=self.start_time + timedelta(days=1),
            end_timestamp=self.end_time + timedelta(days=1)
        )
        event2 = Event.objects.create(
            title="Event 2", 
            start_timestamp=self.start_time,
            end_timestamp=self.end_time
        )
        
        events = Event.objects.all()
        self.assertEqual(events[0], event2)  # Earlier event first
        self.assertEqual(events[1], event1)

    def test_event_clean_validation_valid(self):
        """Test clean method with valid timestamps"""
        event = Event(
            title="Valid Event",
            start_timestamp=self.start_time,
            end_timestamp=self.end_time
        )
        try:
            event.clean()
        except ValidationError:
            self.fail("clean() raised ValidationError unexpectedly!")

    def test_event_clean_validation_invalid(self):
        """Test clean method with invalid timestamps (start > end)"""
        event = Event(
            title="Invalid Event",
            start_timestamp=self.end_time,
            end_timestamp=self.start_time
        )
        with self.assertRaises(ValidationError):
            event.clean()

    def test_event_blank_description(self):
        """Test event with blank description"""
        event = Event.objects.create(
            title="No Description",
            start_timestamp=self.start_time,
            end_timestamp=self.end_time
        )
        self.assertEqual(event.description, "")


class EventSerializerTests(TestCase):
    """Test cases for Event serializer"""

    def setUp(self):
        self.start_time = timezone.now()
        self.end_time = self.start_time + timedelta(hours=2)

    def test_valid_serializer(self):
        """Test serializer with valid data"""
        data = {
            'title': 'Test Event',
            'description': 'A test event',
            'start_timestamp': self.start_time.isoformat(),
            'end_timestamp': self.end_time.isoformat()
        }
        serializer = EventSerializer(data=data)
        self.assertTrue(serializer.is_valid())

    def test_invalid_timestamps(self):
        """Test serializer with invalid timestamps (start > end)"""
        data = {
            'title': 'Invalid Event',
            'start_timestamp': self.end_time.isoformat(),
            'end_timestamp': self.start_time.isoformat()
        }
        serializer = EventSerializer(data=data)
        self.assertFalse(serializer.is_valid())
        self.assertIn('Start timestamp must be before end timestamp', str(serializer.errors))

    def test_empty_title_validation(self):
        """Test serializer with empty title"""
        data = {
            'title': '   ',  # Whitespace only
            'start_timestamp': self.start_time.isoformat(),
            'end_timestamp': self.end_time.isoformat()
        }
        serializer = EventSerializer(data=data)
        self.assertFalse(serializer.is_valid())
        self.assertIn('title', serializer.errors)

    def test_title_stripping(self):
        """Test that title whitespace is stripped"""
        data = {
            'title': '  Test Event  ',
            'start_timestamp': self.start_time.isoformat(),
            'end_timestamp': self.end_time.isoformat()
        }
        serializer = EventSerializer(data=data)
        self.assertTrue(serializer.is_valid())
        self.assertEqual(serializer.validated_data['title'], 'Test Event')


class EventAPITests(APITestCase):
    """Test cases for Event API endpoints"""

    def setUp(self):
        self.user = User.objects.create_user(
            username='testuser',
            password='testpass123'
        )
        self.token = Token.objects.create(user=self.user)
        self.client = APIClient()
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token.key}')
        
        self.start_time = timezone.now()
        self.end_time = self.start_time + timedelta(hours=2)
        
        # Create test events
        self.event1 = Event.objects.create(
            title="Event 1",
            description="First event",
            start_timestamp=self.start_time,
            end_timestamp=self.end_time
        )
        self.event2 = Event.objects.create(
            title="Event 2",
            description="Second event",
            start_timestamp=self.start_time + timedelta(days=1),
            end_timestamp=self.end_time + timedelta(days=1)
        )

    def test_authentication_required(self):
        """Test that authentication is required for API access"""
        self.client.credentials()  # Remove authentication
        url = reverse('herodotus:event-list')
        response = self.client.get(url)
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_list_events(self):
        """Test retrieving list of events"""
        url = reverse('herodotus:event-list')
        response = self.client.get(url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data['results']), 2)

    def test_create_event(self):
        """Test creating a new event"""
        url = reverse('herodotus:event-list')
        data = {
            'title': 'New Event',
            'description': 'A newly created event',
            'start_timestamp': (self.start_time + timedelta(days=2)).isoformat(),
            'end_timestamp': (self.end_time + timedelta(days=2)).isoformat()
        }
        response = self.client.post(url, data, format='json')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(Event.objects.count(), 3)
        new_event = Event.objects.get(title='New Event')
        self.assertEqual(new_event.description, 'A newly created event')

    def test_retrieve_event(self):
        """Test retrieving a specific event"""
        url = reverse('herodotus:event-detail', kwargs={'pk': self.event1.pk})
        response = self.client.get(url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['title'], 'Event 1')

    def test_update_event(self):
        """Test updating an event"""
        url = reverse('herodotus:event-detail', kwargs={'pk': self.event1.pk})
        data = {
            'title': 'Updated Event 1',
            'description': 'Updated description',
            'start_timestamp': self.event1.start_timestamp.isoformat(),
            'end_timestamp': self.event1.end_timestamp.isoformat()
        }
        response = self.client.put(url, data, format='json')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.event1.refresh_from_db()
        self.assertEqual(self.event1.title, 'Updated Event 1')

    def test_delete_event(self):
        """Test deleting an event"""
        url = reverse('herodotus:event-detail', kwargs={'pk': self.event1.pk})
        response = self.client.delete(url)
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        self.assertEqual(Event.objects.count(), 1)

    def test_date_range_filtering(self):
        """Test filtering events by date range"""
        url = reverse('herodotus:event-list')
        
        # Create a specific test event for this test to avoid timezone issues
        test_start = timezone.make_aware(datetime(2023, 1, 15, 10, 0))
        test_end = timezone.make_aware(datetime(2023, 1, 15, 12, 0))
        test_event = Event.objects.create(
            title="Test Range Event",
            start_timestamp=test_start,
            end_timestamp=test_end
        )
        
        # Filter to get events that start before or on 2023-01-16 (day after)
        # This should capture our event which starts on 2023-01-15
        response = self.client.get(url, {
            'start_date': '2023-01-15',
            'end_date': '2023-01-16'  # Day after to capture the event
        })
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        
        # Should find the test event
        test_results = [r for r in response.data['results'] if r['title'] == 'Test Range Event']
        self.assertEqual(len(test_results), 1)
        
        # Clean up
        test_event.delete()

    def test_date_range_filtering_with_datetime(self):
        """Test filtering with datetime format"""
        url = reverse('herodotus:event-list')
        
        # Use datetime format
        start_datetime = self.start_time.isoformat()
        end_datetime = self.end_time.isoformat()
        
        response = self.client.get(url, {
            'start_date': start_datetime,
            'end_date': end_datetime
        })
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data['results']), 1)

    def test_ordering(self):
        """Test event ordering by start_timestamp"""
        url = reverse('herodotus:event-list')
        response = self.client.get(url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        
        results = response.data['results']
        self.assertEqual(results[0]['title'], 'Event 1')  # Earlier event first
        self.assertEqual(results[1]['title'], 'Event 2')

    def test_pagination(self):
        """Test API pagination"""
        # Create many events to test pagination
        for i in range(55):  # More than default page size (50)
            Event.objects.create(
                title=f"Event {i+3}",
                start_timestamp=self.start_time + timedelta(days=i+2),
                end_timestamp=self.end_time + timedelta(days=i+2)
            )
        
        url = reverse('herodotus:event-list')
        response = self.client.get(url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        
        # Should have pagination info
        self.assertIn('count', response.data)
        self.assertIn('next', response.data)
        self.assertEqual(len(response.data['results']), 50)  # Default page size

    def test_invalid_date_format(self):
        """Test that invalid date formats are handled gracefully"""
        url = reverse('herodotus:event-list')
        response = self.client.get(url, {
            'start_date': 'invalid-date',
            'end_date': '2024-13-40'  # Invalid date
        })
        # Should not crash, should return all events
        self.assertEqual(response.status_code, status.HTTP_200_OK)

    def test_create_event_validation_error(self):
        """Test creating event with validation errors"""
        url = reverse('herodotus:event-list')
        data = {
            'title': '',  # Empty title
            'start_timestamp': self.end_time.isoformat(),  # Start after end
            'end_timestamp': self.start_time.isoformat()
        }
        response = self.client.post(url, data, format='json')
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('title', response.data)

    def test_ordering_parameter(self):
        """Test custom ordering via query parameter"""
        url = reverse('herodotus:event-list')
        response = self.client.get(url, {'ordering': '-start_timestamp'})
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        
        results = response.data['results']
        self.assertEqual(results[0]['title'], 'Event 2')  # Later event first
        self.assertEqual(results[1]['title'], 'Event 1')
