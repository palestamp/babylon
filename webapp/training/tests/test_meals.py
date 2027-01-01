from datetime import datetime, timedelta
from decimal import Decimal
from io import BytesIO
from typing import Any
from unittest.mock import Mock, patch
from uuid import uuid4

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from openai.types.responses import ResponseUsage
from PIL import Image

from training.models import Meal, MealEstimate, MealKey
from training.services.meals import STUCK_AFTER, request_estimate
from training.tasks import PHOTOS_KEPT, Estimate, Portion, Spent, estimate, evaluate, purge_meal_photos
from webapp.harness import run_tasks

from .factories import lifter


def usage(input_tokens: int, output_tokens: int) -> ResponseUsage:
    return ResponseUsage.model_validate(
        {
            "input_tokens": input_tokens,
            "input_tokens_details": {"cache_write_tokens": 0, "cached_tokens": 0},
            "output_tokens": output_tokens,
            "output_tokens_details": {"reasoning_tokens": 0},
            "total_tokens": input_tokens + output_tokens,
        }
    )


def egg(eaten_at: str | None = None, grams: float = 50) -> Estimate:
    portion = Portion(name="Egg", grams=grams, kcal_per_100g=150, protein_g_per_100g=12)
    return Estimate(portions=[portion], assumptions="One egg", eaten_at=eaten_at)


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
        self.assertContains(self.client.get(self.page), "estimate with AI")
        self.client.force_login(lifter("other"))
        self.assertEqual(self.client.post(url, {"action": "estimate"}).status_code, 404)
        self.client.force_login(self.me)
        with patch("training.services.meals.estimate_meal") as queued:
            for _ in range(2):
                self.assertEqual(self.client.post(url, {"action": "estimate"}).status_code, 302)
            queued.enqueue.assert_called_once_with(MealEstimate.objects.get().pk)
        self.assertContains(self.client.get(self.page), "estimating…")
        self.client.post(url, {"kcal": "145", "protein": "13"})
        meal.refresh_from_db()
        self.assertEqual((meal.status, meal.kcal), ("manual", 145))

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
        self.assertEqual(
            self.client.post(url, {"action": "estimate", "initial-note": "apple", "note": " "}).status_code, 400
        )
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
            parse.return_value.usage = usage(1000, 200)
            spent = Spent()
            estimate(Meal(note="apple", jpeg=b"photo", logged=timezone.now()), spent)
            kwargs = parse.call_args.kwargs
        self.assertEqual((spent.answers, spent.cost), (1, Decimal("0.002")))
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
            self.assertIsNone(evaluate(Meal(note="apple", logged=timezone.now()), Spent())[0])

    def test_a_default_iphone_photo_is_accepted(self) -> None:
        buf = BytesIO()
        Image.new("RGB", (5712, 4284)).save(buf, format="JPEG")
        self.client.post(self.page, {"action": "add", "photo": SimpleUploadedFile("p.jpg", buf.getvalue())})
        self.assertEqual(Image.open(BytesIO(Meal.objects.get().jpeg)).width, 1024)

    def test_a_heic_photo_is_stored_as_a_small_upright_jpeg(self) -> None:
        pic = Image.new("RGB", (4032, 3024), "red")
        pic.paste("blue", (0, 0, 2016, 3024))
        pic.getexif().update({270: "private", 274: 6})  # taken upright, stored on its side: its left is the top
        buf = BytesIO()
        pic.save(buf, format="HEIF")
        photo = SimpleUploadedFile("IMG_1.HEIC", buf.getvalue(), content_type="image/heic")
        self.assertEqual(self.client.post(self.page, {"action": "add", "photo": photo}).status_code, 302)
        stored = Image.open(BytesIO(Meal.objects.get().jpeg))
        self.assertEqual((stored.format, stored.size), ("JPEG", (768, 1024)))
        self.assertFalse(stored.getexif())
        red, _, blue = stored.convert("RGB").getpixel((384, 10))  # type: ignore[misc]  # (a pixel's type is a union)
        self.assertGreater(blue, red)

        broken = SimpleUploadedFile("IMG_2.HEIC", buf.getvalue()[: len(buf.getvalue()) // 2])
        self.assertContains(self.client.post(self.page, {"action": "add", "photo": broken}), "JPEG, PNG or HEIC")
        self.assertEqual(Meal.objects.count(), 1)

    def test_a_meal_without_a_note_is_named_by_what_the_ai_saw(self) -> None:
        said = "Apple ≈ 180 g, Bread ≈ 30.5 g. One medium apple."
        for status, title, detail in (
            ("estimated", "Apple ≈ 180 g, Bread ≈ 30.5 g", "One medium apple."),
            ("review", "Photo", said),
        ):
            with self.subTest(status=status):
                Meal.objects.all().delete()
                Meal.objects.create(user=self.me, event=uuid4(), jpeg=b"photo", status=status, assumptions=said)
                row = self.client.get(self.page).context["rows"][0]
                self.assertEqual((row.title, row.detail), (title, detail))

    def test_reloading_the_page_with_a_new_key_does_not_replace_it(self) -> None:
        self.assertContains(self.client.post(self.page, {"action": "issue"}), "history.replaceState")
        self.assertNotContains(self.client.get(self.page), "history.replaceState")


@override_settings(OPENAI_API_KEY="test", AI_MEAL_DAILY_LIMIT=20)
class EstimateTests(TestCase):
    """Asking for estimates: when the food was eaten, asking again, the daily limit and what it cost."""

    def setUp(self) -> None:
        self.me = lifter()
        self.client.defaults["HTTP_HOST"] = "127.0.0.1"
        self.client.force_login(self.me)
        self.page = reverse("training:meals")

    def meal(self, **fields: Any) -> Meal:
        return Meal.objects.create(user=self.me, event=uuid4(), **{"note": "egg", **fields})

    def correct(self, meal: Meal, **data: str) -> int:
        """Post the edit form as the page would send it, with `data` typed over what it showed."""
        eaten = timezone.localtime(meal.eaten).strftime("%Y-%m-%dT%H:%M")
        shown = {"note": meal.note, "eaten": eaten, "kcal": meal.kcal, "protein": meal.protein}
        form = {name: "" if value is None else str(value) for name, value in shown.items()}
        hidden = {f"initial-{name}": value for name, value in form.items()}
        url = reverse("training:meal_correct", args=[meal.event])
        return self.client.post(url, {**hidden, **form, **data}).status_code

    def answer(self, result: Estimate | Exception | None) -> None:
        with patch("training.tasks.estimate", side_effect=[result]):
            run_tasks()

    def test_the_note_says_when_it_was_eaten(self) -> None:
        meal = self.meal(note="An egg, yesterday morning")
        yesterday = timezone.localdate() - timedelta(days=1)
        request_estimate(meal)
        self.answer(egg(f"{yesterday}T08:00"))
        meal.refresh_from_db()
        self.assertEqual(
            timezone.localtime(meal.eaten).replace(tzinfo=None), datetime.fromisoformat(f"{yesterday}T08:00")
        )
        self.assertContains(self.client.get(self.page), "Logged this day, eaten")
        self.assertContains(self.client.get(self.page, {"day": yesterday.isoformat()}), "75 kcal")

    def test_the_ai_names_the_meal_and_the_note_stays(self) -> None:
        meal = self.meal(note="So, one egg, a tasty one")
        request_estimate(meal)
        self.answer(egg().model_copy(update={"title": " Boiled\negg. "}))
        meal.refresh_from_db()
        self.assertEqual((meal.title, meal.note), ("Boiled egg", "So, one egg, a tasty one"))
        page = self.client.get(self.page)
        row = page.context["rows"][0]
        self.assertEqual((row.title, row.note, row.detail), ("Boiled egg", meal.note, "Egg ≈ 50 g. One egg"))
        self.assertContains(page, "“So, one egg, a tasty one”")

        self.correct(meal, kcal="80")  # the same meal
        meal.refresh_from_db()
        self.assertEqual(meal.title, "Boiled egg")
        self.correct(meal, note="Two apples")  # another one, not named yet
        row = self.client.get(self.page).context["rows"][0]
        self.assertEqual((row.title, row.note), ("Two apples", ""))

    def test_an_answer_without_a_title_leaves_the_note_as_the_name(self) -> None:
        request_estimate(self.meal())
        self.answer(egg())
        row = self.client.get(self.page).context["rows"][0]
        self.assertEqual((row.title, row.note), ("egg", ""))

    def test_a_senseless_time_is_ignored(self) -> None:
        tomorrow = timezone.localdate() + timedelta(days=1)
        for said in (None, "", "yesterday", f"{tomorrow}T08:00", "1990-01-01T08:00"):
            with self.subTest(said=said):
                meal = self.meal()
                request_estimate(meal)
                self.answer(egg(said))
                eaten = meal.eaten
                meal.refresh_from_db()
                self.assertEqual((meal.eaten, meal.status), (eaten, "estimated"))

    def test_a_time_set_by_hand_stays(self) -> None:
        meal = self.meal()
        self.correct(meal, eaten="2026-01-02T09:30")
        meal.refresh_from_db()
        by_hand = meal.eaten
        request_estimate(meal)
        self.answer(egg("2026-01-01T08:00"))
        meal.refresh_from_db()
        self.assertEqual((meal.eaten, meal.status), (by_hand, "estimated"))

    def test_everything_can_be_edited(self) -> None:
        meal = self.meal(jpeg=b"photo", kcal=75, protein=6, status="estimated", assumptions="One egg")
        self.assertEqual(self.correct(meal, note="Two eggs", eaten="2026-01-02T09:30", remove_photo="on"), 302)
        meal.refresh_from_db()
        self.assertEqual((meal.note, bytes(meal.jpeg), meal.status, meal.kcal), ("Two eggs", b"", "estimated", 75))
        self.assertEqual(timezone.localtime(meal.eaten).strftime("%Y-%m-%d %H:%M"), "2026-01-02 09:30")
        self.correct(meal, kcal="150", protein="12")
        meal.refresh_from_db()
        self.assertEqual((meal.status, meal.kcal, meal.assumptions), ("manual", 150, ""))
        for wrong in ({"kcal": ""}, {"eaten": ""}, {"eaten": "2999-01-01T10:00"}, {"note": ""}, {"kcal": "-1"}):
            with self.subTest(wrong=wrong):
                self.assertEqual(self.correct(meal, **wrong), 400)

    def test_old_photos_are_deleted_and_their_meals_stay(self) -> None:
        old = self.meal(note="", jpeg=b"old", kcal=75, protein=6, status="manual")
        recent = self.meal(jpeg=b"recent", recording=b"recent")
        Meal.objects.filter(pk=old.pk).update(recording=b"never became text")
        Meal.objects.filter(pk=old.pk).update(logged=timezone.now() - PHOTOS_KEPT - timedelta(minutes=1))
        Meal.objects.filter(pk=recent.pk).update(logged=timezone.now() - PHOTOS_KEPT + timedelta(minutes=1))
        self.assertEqual(purge_meal_photos.call(), "Deleted 1 meal photo(s) and 1 recording(s).")
        old.refresh_from_db()
        recent.refresh_from_db()
        self.assertEqual((bytes(old.jpeg), old.kcal, bytes(recent.jpeg)), (b"", 75, b"recent"))
        self.assertEqual((bytes(old.recording), bytes(recent.recording)), (b"", b"recent"))

        row = next(row for row in self.client.get(self.page).context["rows"] if row.meal == old)
        self.assertEqual((row.title, row.can_estimate), ("Meal", False))
        self.assertEqual(self.correct(old, kcal="80"), 302)  # still editable, with neither photo nor note
        old.refresh_from_db()
        self.assertEqual(self.correct(old, action="estimate"), 400)  # nothing to send
        self.assertEqual(self.correct(old, note="An egg", action="estimate"), 302)
        old.refresh_from_db()
        self.assertEqual((old.kcal, old.status), (80, "pending"))

    def test_an_estimate_that_arrives_while_editing_is_kept(self) -> None:
        shown = self.meal()
        request_estimate(shown)
        self.answer(egg())
        self.correct(shown, note="A boiled egg")  # from a page older than the estimate
        shown.refresh_from_db()
        # both are kept, but the numbers were estimated from the old note
        self.assertEqual((shown.note, shown.kcal, shown.source), ("A boiled egg", 75, "stale"))

    def test_estimate_again(self) -> None:
        for status in ("estimated", "manual"):
            with self.subTest(status=status):
                meal = self.meal(kcal=1, protein=1, status=status)
                self.assertContains(self.client.get(self.page), "estimate again with AI")
                self.correct(meal, note="Two eggs", action="estimate")
                self.answer(egg(grams=100))
                meal.refresh_from_db()
                self.assertEqual((meal.note, meal.kcal, meal.status), ("Two eggs", 150, "estimated"))

    def test_the_numbers_stay_when_the_new_estimate_fails(self) -> None:
        meal = self.meal(kcal=75, protein=6, status="manual")
        request_estimate(meal)
        self.answer(None)
        meal.refresh_from_db()
        self.assertEqual((meal.kcal, meal.status), (75, "review"))

    def test_an_unexpected_error_leaves_the_meal_to_retry(self) -> None:
        meal = self.meal()
        request_estimate(meal)
        with self.assertLogs(level="ERROR"):
            self.answer(RuntimeError("boom"))
        meal.refresh_from_db()
        self.assertEqual((meal.status, MealEstimate.objects.get().outcome), ("review", "failed"))

    def test_a_stuck_estimate_can_be_asked_for_again(self) -> None:
        meal = self.meal()
        request_estimate(meal)
        self.assertContains(self.client.get(self.page), "every 3s")
        long_ago = timezone.now() - STUCK_AFTER
        Meal.objects.update(asked=long_ago)
        MealEstimate.objects.update(requested_at=long_ago)
        page = self.client.get(self.page)
        self.assertNotContains(page, "every 3s")
        self.assertContains(page, "estimate with AI")
        request_estimate(meal)
        self.answer(egg())  # one request: the old one is skipped
        meal.refresh_from_db()
        self.assertEqual(meal.status, "estimated")
        self.assertEqual(
            list(MealEstimate.objects.order_by("pk").values_list("outcome", flat=True)), ["skipped", "estimated"]
        )

    @override_settings(AI_MEAL_DAILY_LIMIT=2)
    def test_the_daily_limit(self) -> None:
        for _ in range(3):
            self.client.post(self.page, {"action": "add", "note": "egg", "estimate": "1"})
        self.assertEqual(MealEstimate.objects.count(), 2)
        refused = Meal.objects.get(status="saved")  # logged all the same
        self.assertIn("limit of 2", refused.assumptions)
        self.correct(refused, note="Two eggs", action="estimate")
        self.assertContains(self.client.get(self.page), "limit of 2")
        refused.refresh_from_db()
        self.assertEqual((refused.status, refused.note), ("saved", "Two eggs"))
        request_estimate(Meal.objects.create(user=lifter("her"), event=uuid4(), note="egg"))  # her own limit
        MealEstimate.objects.update(requested_at=timezone.localtime() - timedelta(days=1))
        request_estimate(refused)

    def test_the_shortcut_is_told_what_happened(self) -> None:
        secret = self.client.post(self.page, {"action": "issue", "estimate": "on"}).context["secret"]
        url, event = reverse("training:meal_capture"), str(uuid4())
        said = [
            self.client.post(url, {"note": "egg", "event": event}, HTTP_AUTHORIZATION=f"Bearer {secret}").json()
            for _ in range(2)
        ]
        self.assertEqual(
            [answer["message"] for answer in said], ["Saved. Estimating calories and protein.", "Already saved."]
        )

    def test_both_requests_of_an_estimate_are_paid_for(self) -> None:
        meal = self.meal(jpeg=b"photo")
        request_estimate(meal)
        with patch("training.tasks.OpenAI") as factory:
            parse = factory.return_value.__enter__.return_value.responses.parse
            nothing = Estimate(portions=[], assumptions="")
            parse.side_effect = [
                Mock(output_parsed=nothing, usage=usage(1000, 100)),
                Mock(output_parsed=egg(), usage=usage(500, 100)),
            ]
            run_tasks()
        attempt = MealEstimate.objects.get()
        self.assertEqual((attempt.input_tokens, attempt.output_tokens), (1500, 200))
        self.assertEqual((attempt.cost, attempt.outcome), (Decimal("0.0025"), "estimated"))

    def test_the_admin_shows_spending_by_day_and_by_meal(self) -> None:
        meal = self.meal(note="secret snack")
        now = timezone.localtime()  # local: a day before is a calendar day, also over a clock change
        for when, cost in ((now, "0.0025"), (now, "0.0015"), (now - timedelta(days=1), "0.01")):
            MealEstimate.objects.create(user=self.me, meal=meal, requested_at=when, cost=Decimal(cost))
        self.client.force_login(User.objects.create_superuser("owner"))
        url = reverse("admin:training_mealestimate_changelist")
        page = self.client.get(url)
        self.assertEqual(
            [(row["estimates"], row["spent"]) for row in page.context["by_day"]], [(2, "$0.0040"), (1, "$0.0100")]
        )
        self.assertContains(page, f"#{meal.pk} ($0.0140)")
        self.assertNotContains(page, "secret snack")
        self.assertContains(self.client.get(reverse("admin:index")), "2 estimates today, $0.0140 in 30 days")
        meal.delete()
        self.assertContains(self.client.get(url), "deleted")
