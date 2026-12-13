from django.test import TestCase
from django.urls import reverse

from .factories import lifter


class HomeTests(TestCase):
    def test_anonymous_visitors_are_sent_to_login(self) -> None:
        response = self.client.get(reverse("training:home"), HTTP_HOST="127.0.0.1")

        self.assertRedirects(response, f"{reverse('login')}?next={reverse('training:home')}")

    def test_home_shows_the_empty_day_with_the_training_stylesheet(self) -> None:
        self.client.force_login(lifter())

        response = self.client.get(reverse("training:home"), HTTP_HOST="127.0.0.1")

        self.assertContains(response, "No workouts yet")
        self.assertContains(response, "training/css/training.css")
        self.assertContains(response, 'name="viewport" content="width=device-width')
