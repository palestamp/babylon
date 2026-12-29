from io import BytesIO
from unittest.mock import patch
from uuid import uuid4

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from PIL import Image

from training.models import Meal, MealKey
from training.tasks import Estimate, Portion, estimate, evaluate
from webapp.harness import run_tasks

from .factories import lifter


@override_settings(OPENAI_API_KEY="")
class MealTests(TestCase):
    def setUp(self) -> None:
        self.me = lifter()
        self.client.defaults["HTTP_HOST"] = "127.0.0.1"
        self.client.force_login(self.me)
        self.page = reverse("training:meals")
        self.capture = reverse("training:meal_capture")
        self.phone = Client(enforce_csrf_checks=True, HTTP_HOST="127.0.0.1")

    def issue(self) -> None:
        result = self.client.post(self.page, {"action": "issue", "estimate": "on"})
        secret = result.context["secret"]
        self.assertNotContains(self.client.get(self.page), secret)
        self.assertNotEqual(secret, MealKey.objects.get().digest)
        self.phone.defaults["HTTP_AUTHORIZATION"] = "Bearer " + secret

    def test_key_only(self) -> None:
        self.assertEqual(self.client.post(self.capture, {"note": "eggs"}).status_code, 401)
        self.assertEqual(self.phone.post(self.page, {"action": "issue"}).status_code, 403)
        self.issue()
        self.assertEqual(self.phone.get(self.page).status_code, 302)
        self.assertEqual(self.phone.post(self.capture, {"note": "eggs"}).status_code, 201)
        self.client.post(self.page, {"action": "revoke"})
        self.assertEqual(self.phone.post(self.capture, {"note": "eggs"}).status_code, 401)

    def test_access_revoked(self) -> None:
        self.issue()
        self.me.user_permissions.clear()
        self.assertEqual(self.phone.post(self.capture, {"note": "eggs"}).status_code, 401)

    def test_safari(self) -> None:
        self.assertEqual(
            self.client.post(self.page, {"action": "add", "note": "Омлет"}).status_code,
            302,
        )
        self.assertContains(self.client.get(self.page), "Омлет")
        meal = Meal.objects.get()
        url = reverse("training:meal_correct", args=[meal.event])
        self.client.post(url, {"kcal": "430", "protein": "26"})
        self.assertContains(self.client.get(self.page), "430 kcal")
        self.client.post(url, {"action": "delete"})
        self.assertFalse(Meal.objects.exists())

    def test_image_and_retry(self) -> None:
        self.issue()
        buf = BytesIO()
        pic = Image.new("RGB", (1250, 560))
        exif = Image.Exif()
        exif[270] = "private"
        pic.save(buf, format="JPEG", exif=exif)
        event = str(uuid4())
        for code in (201, 200):
            result = self.phone.post(
                self.capture,
                {
                    "event": event,
                    "photo": SimpleUploadedFile("test.jpg", buf.getvalue()),
                },
            )
            self.assertEqual(result.status_code, code)
        meal = Meal.objects.get()
        self.assertEqual(meal.status, "saved")
        photo = reverse("training:meal_photo", args=[event])
        image = Image.open(BytesIO(self.client.get(photo).content))
        self.assertEqual(image.width, 1024)
        self.assertNotIn(270, image.getexif())
        self.assertContains(self.client.get(self.page), photo)
        self.client.force_login(lifter("other"))
        self.assertNotContains(self.client.get(self.page), photo)
        self.assertEqual(self.client.get(photo).status_code, 404)
        self.assertEqual(
            self.client.post(reverse("training:meal_correct", args=[event]), {"action": "delete"}).status_code,
            404,
        )
        self.assertTrue(Meal.objects.exists())

    def test_bad_input(self) -> None:
        self.issue()
        for data in (
            {},
            {"photo": SimpleUploadedFile("bad.jpg", b"bad")},
            {"event": "bad", "note": "egg"},
        ):
            self.assertEqual(self.phone.post(self.capture, data).status_code, 400)

    @override_settings(OPENAI_API_KEY="test")
    def test_worker(self) -> None:
        self.issue()
        self.phone.post(self.capture, {"note": "egg"})
        self.assertEqual(Meal.objects.get().status, "pending")
        result = Estimate(
            portions=[Portion(name="Egg", grams=50, kcal_per_100g=150, protein_g_per_100g=12)], assumptions="One egg"
        )
        with patch("training.tasks.estimate", return_value=result):
            run_tasks()
        self.assertContains(self.client.get(self.page), "75 kcal")
        self.assertContains(self.client.get(self.page), "One egg")

    @override_settings(OPENAI_API_KEY="test")
    def test_request_ai_for_existing_meal(self) -> None:
        meal = Meal.objects.create(user=self.me, event=uuid4(), note="Two eggs")
        url = reverse("training:meal_correct", args=[meal.event])
        self.assertContains(self.client.get(self.page), "Estimate with AI")
        self.client.force_login(lifter("other"))
        self.assertEqual(self.client.post(url, {"action": "estimate"}).status_code, 404)
        self.client.force_login(self.me)
        with patch("training.views.meals.estimate_meal") as queued:
            for _ in range(2):
                self.assertEqual(self.client.post(url, {"action": "estimate"}).status_code, 302)
            queued.enqueue.assert_called_once_with(meal.pk)
        self.assertContains(self.client.get(self.page), "Estimating calories")
        self.client.post(url, {"kcal": "145", "protein": "13"})
        self.client.post(url, {"action": "estimate"})
        meal.refresh_from_db()
        self.assertEqual(meal.status, "manual")

    @override_settings(OPENAI_API_KEY="test")
    def test_review_can_retry(self) -> None:
        self.client.post(self.page, {"action": "add", "note": "egg", "estimate": "1"})
        with patch("training.tasks.estimate", return_value=None):
            run_tasks()
        self.assertContains(self.client.get(self.page), "Could not estimate")
        meal = Meal.objects.get()
        self.client.post(reverse("training:meal_correct", args=[meal.event]), {"action": "estimate"})
        with patch(
            "training.tasks.estimate",
            return_value=Estimate(
                portions=[Portion(name="Egg", grams=50, kcal_per_100g=150, protein_g_per_100g=12)], assumptions="Egg"
            ),
        ):
            run_tasks()
        self.assertContains(self.client.get(self.page), "75 kcal")

    @override_settings(OPENAI_API_KEY="test")
    def test_single_fruit_and_note_fallback(self) -> None:
        meal = Meal.objects.create(user=self.me, event=uuid4(), note="Яблоко маленькое", jpeg=b"placeholder")
        url = reverse("training:meal_correct", args=[meal.event])
        unclear = Estimate(portions=[], assumptions="")
        fruit = Estimate(
            portions=[Portion(name="Яблоко", grams=150, kcal_per_100g=52, protein_g_per_100g=0.3)], assumptions=""
        )
        self.client.post(url, {"action": "estimate"})
        with patch("training.tasks.estimate", side_effect=[unclear, fruit]) as attempt:
            run_tasks()
        self.assertEqual(attempt.call_count, 2)
        assert attempt.call_args is not None
        self.assertTrue(attempt.call_args.kwargs["note_only"])
        meal.refresh_from_db()
        self.assertEqual((meal.status, meal.kcal, meal.protein), ("estimated", 78, 0))
        self.assertIn("note only", meal.assumptions)

    @override_settings(OPENAI_API_KEY="test")
    def test_note_correction_without_photo(self) -> None:
        from openai import OpenAIError

        meal = Meal.objects.create(user=self.me, event=uuid4(), note="apple", status="review")
        url = reverse("training:meal_correct", args=[meal.event])
        self.assertEqual(self.client.post(url, {"action": "estimate", "note": " "}).status_code, 400)
        self.client.post(url, {"action": "estimate", "note": "One small apple"})
        with patch("training.tasks.estimate", side_effect=OpenAIError("private content")) as attempt:
            run_tasks()
        self.assertEqual(attempt.call_count, 1)
        meal.refresh_from_db()
        self.assertEqual(meal.note, "One small apple")
        self.assertEqual(meal.status, "review")
        self.assertNotIn("private content", meal.assumptions)
        self.assertIn("request failed", meal.assumptions)

    @override_settings(OPENAI_API_KEY="test", AI_MEAL_MODEL="food-model", AI_CHAT_MODEL="other-model")
    def test_photo_uses_dedicated_model(self) -> None:
        with patch("training.tasks.OpenAI") as factory:
            parse = factory.return_value.__enter__.return_value.responses.parse
            estimate(Meal(note="apple", jpeg=b"photo"))
            kwargs = parse.call_args.kwargs
        self.assertEqual(kwargs["model"], "food-model")
        self.assertIs(kwargs["store"], False)
        self.assertIs(kwargs["text_format"], Estimate)
        self.assertEqual([part["type"] for part in kwargs["input"][0]["content"]], ["input_text", "input_image"])

    def test_round_only_after_adding_all_portions(self) -> None:
        fruit = Portion(name="apple", grams=150, kcal_per_100g=52, protein_g_per_100g=0.3)
        result = Estimate(portions=[fruit, fruit], assumptions="")
        self.assertEqual((result.kcal, result.protein_g), (156, 1))
        invalid = Estimate(portions=[fruit.model_copy(update={"grams": -2})], assumptions="")
        with patch("training.tasks.estimate", return_value=invalid):
            self.assertIsNone(evaluate(Meal(note="apple"))[0])
