from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from planner.models import Setting, Step
from planner.services import config
from planner.services.scheduler import replan, stored_limits

from .helpers import NOW, at, make_chain


class ConfigTests(TestCase):
    def test_defaults_come_from_the_environment_settings(self) -> None:
        with override_settings(PLANNER_MAX_BLOCK_MINUTES=90):
            self.assertEqual(config.values()["max_block_minutes"], 90)

    def test_a_stored_value_wins_and_a_default_value_is_not_stored(self) -> None:
        config.save({"max_block_minutes": 45, "max_daily_minutes": 300})

        self.assertEqual(config.values()["max_block_minutes"], 45)
        self.assertEqual(
            list(Setting.objects.values_list("key", flat=True)), ["max_block_minutes"]
        )  # 300 is the default

        config.save({"max_block_minutes": None})

        self.assertFalse(Setting.objects.exists())

    def test_the_planner_uses_the_stored_limits(self) -> None:
        config.save(
            {
                "max_block_minutes": 0,
                "max_daily_minutes": config.UNLIMITED,
                "rest_minutes_per_hour": 30,
                "max_rest_minutes": 40,
            }
        )

        limits = stored_limits()

        self.assertIsNone(limits.block)
        self.assertIsNone(limits.daily)
        self.assertEqual(limits.rest_for(timedelta(hours=9)), timedelta(minutes=40))  # the maximum, not 4 h 30 min

        config.save({"max_daily_minutes": 0})

        self.assertEqual(stored_limits().daily, timedelta())  # none at all, not unlimited

    def test_a_changed_rest_rate_moves_the_plan(self) -> None:
        chain = make_chain(0, draining=True, deadline=at(12, 7, 22))  # both today
        for _ in range(2):
            Step.objects.create(series=chain, position=chain.steps.count() + 1, title="s", duration_minutes=60)
        replan(NOW)
        before = [s.start for s in chain.steps.order_by("position")]

        config.save({"rest_minutes_per_hour": 30})
        replan(NOW)

        after = [s.start for s in chain.steps.order_by("position")]
        self.assertEqual(before, [at(12, 7, 18), at(12, 7, 19, 15)])
        self.assertEqual(after, [at(12, 7, 18), at(12, 7, 19, 30)])


class SettingsPageTests(TestCase):
    def setUp(self) -> None:
        self.client.defaults["HTTP_HOST"] = "127.0.0.1"
        self.client.force_login(get_user_model().objects.create_superuser("u", password="p"))
        self.url = reverse("planner:settings")

    def data(self, **extra: str) -> dict[str, str]:
        return {d.key: "" for d in config.definitions()} | extra

    def test_the_table_lists_every_setting_with_its_default(self) -> None:
        page = self.client.get(self.url)

        for definition in config.definitions():
            self.assertContains(page, definition.label)
            hint = definition.hint(definition.default)
            self.assertContains(page, hint.split(".")[0], html=False)
            self.assertNotContains(page, ">{value}")

    def test_saving_stores_the_values_and_replans(self) -> None:
        response = self.client.post(self.url, self.data(max_block_minutes="60"), follow=True)

        self.assertContains(response, "Settings saved")
        self.assertEqual(config.values()["max_block_minutes"], 60)
        self.assertContains(response, "changed")

    def test_an_empty_field_returns_to_the_default(self) -> None:
        config.save({"max_block_minutes": 60})

        self.client.post(self.url, self.data())

        self.assertFalse(Setting.objects.exists())

    def test_reset_clears_everything(self) -> None:
        config.save({"max_block_minutes": 60, "rest_minutes_per_hour": 5})

        self.client.post(self.url, self.data(max_block_minutes="60", reset="1"))

        self.assertFalse(Setting.objects.exists())

    def test_the_look_of_events_is_picked_by_name(self) -> None:
        default = {
            "pattern": "grain",
            "shape": "clouds",
            "size": "4",
            "depth": "4",
            "hues": "three",
            "strength": "strong",
        }
        self.assertEqual(config.look(), default)

        response = self.client.post(self.url, self.data(event_pattern="lines", event_shape="bottom"), follow=True)

        self.assertEqual(config.look(), default | {"pattern": "lines", "shape": "bottom"})
        self.assertContains(response, "Pattern changed from grain to thin lines")
        self.assertContains(response, 'data-pattern="lines" data-shape="bottom"')  # the preview
        self.assertContains(self.client.get(reverse("planner:week")), 'data-pattern="lines" data-shape="bottom"')

        self.client.post(self.url, self.data(event_pattern="glitter"))

        self.assertEqual(config.look()["pattern"], "lines")

    def test_the_clouds_have_sliders(self) -> None:
        response = self.client.post(self.url, self.data(event_size="6", event_depth="2"), follow=True)

        self.assertContains(response, "Cloud size changed from 4 of 6 to 6 of 6")
        self.assertContains(response, "/6/2.webp")  # the preview
        self.assertContains(response, 'type="range"', count=2)

        self.client.post(self.url, self.data(event_size="7"))

        self.assertEqual(config.look()["size"], "6")

    def test_every_preset_is_a_look_that_can_be_saved(self) -> None:
        page = self.client.get(self.url)
        for name, preset in config.PRESETS:
            with self.subTest(name):
                self.assertContains(page, name)
                self.client.post(self.url, self.data(**{config.LOOK + key: value for key, value in preset.items()}))
                self.assertEqual(config.look() | preset, config.look())

    def test_a_stored_choice_that_is_gone_is_the_default(self) -> None:
        Setting.objects.create(key="event_pattern", value=99)
        Setting.objects.create(key="event_size", value=0)

        self.assertEqual(config.look()["pattern"], "grain")
        self.assertEqual(config.look()["size"], "4")

    def test_nonsense_is_refused(self) -> None:
        response = self.client.post(self.url, self.data(max_block_minutes="-5", max_rest_minutes="12"))

        self.assertEqual(response.status_code, 200)
        self.assertFalse(Setting.objects.exists())
        self.assertContains(response, "greater than or equal to")
        self.assertContains(response, "multiple of step size 5")
