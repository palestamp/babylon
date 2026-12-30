from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.urls import reverse

from tasks import scheduling
from tasks.models import ScheduledTask
from webapp.background import Schedule
from webapp.harness import QueryBudgetCase

from .test_tasks import good


class AdminScheduleBudgets(QueryBudgetCase):
    def setUp(self) -> None:
        self.schedules: dict[str, Schedule] = {}
        for module in ("tasks.scheduling", "tasks.admin"):
            patcher = patch(f"{module}.schedules", return_value=self.schedules)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.client.force_login(get_user_model().objects.create_superuser("u", password="p"))

    def grow(self, count: int) -> None:
        for _ in range(count):
            name = f"task{len(self.schedules)}"
            self.schedules[name] = Schedule(good, "Works", title="Works", every_minutes=5)
            row = ScheduledTask.objects.create(name=name, every_minutes=5)
            scheduling.enqueue(row)

    def test_schedules(self) -> None:
        self.grow(1)
        # session, user, the worker's heartbeat (twice), the counts of the list, its rows, their last results
        self.assert_budget(lambda: self.client.get(reverse("admin:tasks_scheduledtask_changelist")), 8)
