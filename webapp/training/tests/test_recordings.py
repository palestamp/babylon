"""A spoken meal: the phone sends a recording, the worker writes it down and estimates from that."""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import timedelta
from decimal import Decimal
from typing import Any
from unittest.mock import Mock, patch
from uuid import uuid4

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from openai import OpenAIError
from openai.types.audio import Transcription

from training.models import Meal, MealEstimate, MealKey
from training.recordings import MAX_MB, audio_kind
from training.services.meals import request_estimate
from training.tasks import Spent
from training.views.meals import digest
from webapp.harness import run_tasks

from .factories import lifter
from .test_meals import egg, usage

M4A = b"\x00\x00\x00\x1cftypM4A " + b"\x00" * 50


def heard(text: str, seconds: float | None = 6) -> Transcription:
    billed = None if seconds is None else {"type": "duration", "seconds": seconds}
    return Transcription.model_validate({"text": text, "usage": billed})


class AudioKindTests(SimpleTestCase):
    def test_a_recording_is_known_by_its_first_bytes(self) -> None:
        for data, kind in (
            (M4A, "m4a"),
            (b"RIFF\x00\x00\x00\x00WAVEfmt ", "wav"),
            (b"ID3\x04", "mp3"),
            (b"\xff\xfb\x90\x00", "mp3"),
            (b"OggS", "ogg"),
            (b"fLaC", "flac"),
            (b"\x1a\x45\xdf\xa3", "webm"),
            (b"\xff\xf1\x50\x80", None),  # bare AAC, which the provider doesn't read
            (b"caff\x00\x01", None),
            (b"\xff", None),  # cut off
            (b"", None),
        ):
            with self.subTest(data=data):
                self.assertEqual(audio_kind(data), kind)


@override_settings(OPENAI_API_KEY="test")
class RecordingTests(TestCase):
    def setUp(self) -> None:
        self.me = lifter()
        self.client.defaults["HTTP_HOST"] = "127.0.0.1"
        self.client.force_login(self.me)
        self.page = reverse("training:meals")
        self.key = MealKey.objects.create(user=self.me, digest=digest("meal_key"), estimate=True)

    def send(self, audio: bytes = M4A, **data: Any) -> Any:
        sent = {"audio": SimpleUploadedFile("Recording.m4a", audio), **data}
        return self.client.post(reverse("training:meal_capture"), sent, HTTP_AUTHORIZATION="Bearer meal_key")

    @contextmanager
    def provider(self, said: Transcription | Exception, *answers: Any) -> Iterator[tuple[Mock, Mock]]:
        """OpenAI, which hears `said` and answers the estimate with `answers` (else with an egg)."""
        with patch("training.tasks.OpenAI") as factory:
            client = factory.return_value.__enter__.return_value
            client.audio.transcriptions.create.side_effect = [said]
            client.responses.parse.side_effect = answers or [Mock(output_parsed=egg(), usage=usage(1000, 100))]
            yield client.audio.transcriptions.create, client.responses.parse

    def test_a_recording_becomes_the_note_and_the_estimate(self) -> None:
        event = str(uuid4())
        self.assertEqual(self.send(event=event).json()["message"], "Saved. Estimating calories and protein.")
        self.assertEqual(self.send(event=event).json()["message"], "Already saved.")
        self.assertContains(self.client.get(self.page), "Recording")
        meal = Meal.objects.get()
        yesterday = timezone.localtime(meal.logged) - timedelta(days=1)

        answer = egg(yesterday.strftime("%Y-%m-%dT%H:%M")).model_copy(update={"title": "Варёное яйцо"})
        eaten = Mock(output_parsed=answer, usage=usage(1000, 100))
        with self.provider(heard(" Вчера одно яйцо. "), eaten) as (transcribe, estimate):
            run_tasks()

        meal.refresh_from_db()
        self.assertEqual((meal.note, bytes(meal.recording)), ("Вчера одно яйцо.", b""))
        self.assertEqual(meal.title, "Варёное яйцо")  # what was said stays a note of its own
        self.assertEqual((meal.status, meal.kcal), ("estimated", 75))
        self.assertEqual(timezone.localdate(meal.eaten), yesterday.date())
        self.assertEqual(transcribe.call_args.kwargs["model"], "gpt-transcribe")
        self.assertEqual(transcribe.call_args.kwargs["file"], ("note.m4a", M4A))
        self.assertEqual(estimate.call_args.kwargs["input"][0]["content"][0]["text"], "Вчера одно яйцо.")
        attempt = MealEstimate.objects.get()  # one of the day's estimates, not two
        self.assertEqual((attempt.outcome, attempt.speech_seconds), ("estimated", 6))
        self.assertEqual(attempt.cost, Decimal("0.001950"))  # 0.0015 for the tokens, 0.00045 for 6 seconds
        self.client.force_login(User.objects.create_superuser("owner"))
        self.assertContains(self.client.get(reverse("admin:training_mealestimate_changelist")), ">6 s<")

    def test_an_unknown_length_is_an_unknown_cost(self) -> None:
        self.send()
        with self.provider(heard("an egg", seconds=None)):
            run_tasks()
        attempt = MealEstimate.objects.get()
        self.assertEqual((attempt.input_tokens, attempt.speech_seconds, attempt.cost), (1000, None, None))
        self.assertIsNone(Spent().cost)

    def test_a_failure_keeps_the_recording_to_try_again(self) -> None:
        self.send()
        with (
            self.provider(OpenAIError("private words")) as (_, estimate),
            self.assertLogs("training.tasks", "WARNING") as logs,
        ):
            run_tasks()
        estimate.assert_not_called()
        self.assertNotIn("private words", str(logs.output))
        meal = Meal.objects.get()
        self.assertEqual((meal.status, bytes(meal.recording)), ("review", M4A))
        self.assertEqual(MealEstimate.objects.get().outcome, "failed")
        page = self.client.get(self.page)
        self.assertContains(page, "Could not turn the recording into text")
        self.assertContains(page, "estimate with AI")

        url = reverse("training:meal_correct", args=[meal.event])
        self.assertEqual(self.client.post(url, {"action": "estimate"}).status_code, 302)
        with self.provider(heard("an egg")):
            run_tasks()
        meal.refresh_from_db()
        self.assertEqual((meal.note, meal.status, bytes(meal.recording)), ("an egg", "estimated", b""))

    def test_silence_is_said_and_paid_for(self) -> None:
        self.send()
        with self.provider(heard("")) as (_, estimate):
            run_tasks()
        estimate.assert_not_called()
        meal = Meal.objects.get()
        self.assertIn("Nothing was heard", meal.assumptions)
        self.assertEqual(MealEstimate.objects.get().cost, Decimal("0.000450"))

    def test_silence_with_a_photo_leaves_the_photo(self) -> None:
        self.send()
        Meal.objects.update(jpeg=b"photo")
        with self.provider(heard("")) as (_, estimate):
            run_tasks()
        content = estimate.call_args.kwargs["input"][0]["content"]
        self.assertEqual([part["type"] for part in content], ["input_text", "input_image"])
        self.assertEqual(Meal.objects.get().status, "estimated")

    def test_a_typed_note_wins(self) -> None:
        """Typed before the worker gets to it, or while it listens."""
        for late in (False, True):
            with self.subTest(late=late):
                Meal.objects.all().delete()
                self.send()
                meal = Meal.objects.get()
                url = reverse("training:meal_correct", args=[meal.event])

                def type_it(url: str = url, **kwargs: Any) -> Transcription:
                    self.client.post(url, {"initial-note": "", "note": "two eggs"})
                    return heard("an egg")

                if not late:
                    type_it()
                with self.provider(heard("an egg")) as (transcribe, estimate):
                    transcribe.side_effect = type_it
                    run_tasks()
                self.assertEqual(transcribe.called, late)
                estimate.assert_not_called()
                meal.refresh_from_db()
                self.assertEqual((meal.note, meal.status, bytes(meal.recording)), ("two eggs", "saved", b""))

    def test_a_note_sent_along_is_kept(self) -> None:
        self.send(note="At work:")
        with self.provider(heard("an egg")):
            run_tasks()
        self.assertEqual(Meal.objects.get().note, "At work: an egg")

    def test_what_is_refused_is_said_and_not_saved(self) -> None:
        self.assertIn("M4A", self.send(b"no recording").json()["message"])
        self.assertIn(f"{MAX_MB} MB", self.send(M4A + bytes(MAX_MB * 1024 * 1024)).json()["message"])
        with override_settings(OPENAI_API_KEY=""):
            self.assertIn("switched off", self.send().json()["message"])
        self.key.estimate = False
        self.key.save()
        refused = self.send()
        self.assertEqual(refused.status_code, 400)
        self.assertIn("estimates switched on", refused.json()["message"])
        self.assertFalse(Meal.objects.exists())

    @override_settings(AI_MEAL_DAILY_LIMIT=0)
    def test_the_daily_limit_keeps_the_recording_for_another_day(self) -> None:
        self.assertIn("Saved without an estimate.", self.send().json()["message"])
        meal = Meal.objects.get()
        self.assertEqual(bytes(meal.recording), M4A)
        with override_settings(AI_MEAL_DAILY_LIMIT=1):
            request_estimate(meal)
        self.assertEqual(MealEstimate.objects.count(), 1)

    def test_the_page_s_own_form_takes_no_recording(self) -> None:
        audio = SimpleUploadedFile("Recording.m4a", M4A)
        self.assertContains(self.client.post(self.page, {"action": "add", "audio": audio}), "Add a photo or note.")
        self.assertFalse(Meal.objects.exists())
