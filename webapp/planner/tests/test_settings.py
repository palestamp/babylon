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
            {"max_block_minutes": 0, "max_daily_minutes": 0, "rest_minutes_per_hour": 30, "full_block_minutes": 60}
        )

        limits = stored_limits()

        self.assertIsNone(limits.block)
        self.assertIsNone(limits.daily)
        self.assertEqual(limits.rest_for(timedelta(hours=9)), timedelta(minutes=30))  # capped at the 60 minutes set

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
        """The form as the page sends it: empty numbers, and the flags that are on."""
        return {d.key: "on" if d.flag else "" for d in config.definitions() if not d.flag or d.default} | extra

    def test_the_table_lists_every_setting_with_its_default(self) -> None:
        page = self.client.get(self.url)

        for definition in config.definitions():
            self.assertContains(page, definition.label)
            self.assertContains(page, definition.help.split(".")[0])
        self.assertContains(page, "settings</a>")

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

    def test_a_flag_is_a_checkbox(self) -> None:
        self.assertContains(self.client.get(self.url), 'name="event_grain"')
        data = self.data()
        del data["event_grain"]  # a cleared checkbox isn't sent

        self.client.post(self.url, data)

        self.assertEqual(config.values()[config.EVENT_GRAIN], 0)
        page = self.client.get(self.url)
        self.assertInHTML(
            '<input type="checkbox" name="event_grain" id="id_event_grain" aria-describedby="id_event_grain_helptext">',
            page.content.decode(),
        )

        self.client.post(self.url, self.data())

        self.assertFalse(Setting.objects.exists())

    def test_nonsense_is_refused(self) -> None:
        response = self.client.post(self.url, self.data(max_block_minutes="-5", full_block_minutes="1"))

        self.assertEqual(response.status_code, 200)
        self.assertFalse(Setting.objects.exists())
        self.assertContains(response, "greater than or equal to")
