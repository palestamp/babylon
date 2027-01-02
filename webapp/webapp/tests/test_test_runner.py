"""What the next Django removes fails a test, also in the processes of `--parallel`."""

import pickle
import unittest
import warnings
from unittest.mock import Mock

from django.test import SimpleTestCase
from django.utils.deprecation import RemovedInDjango2028Warning
from playwright.sync_api import Page

from webapp.harness import BrowserTestCase
from webapp.test_runner import StrictRunner


class TestStrictRunner(SimpleTestCase):
    def test_a_process_of_a_parallel_run_fails_on_a_deprecation(self) -> None:
        raised: list[bool] = []

        def deprecated() -> None:
            try:
                warnings.warn("going away", RemovedInDjango2028Warning, stacklevel=1)
            except RemovedInDjango2028Warning:
                raised.append(True)

        with warnings.catch_warnings():
            warnings.simplefilter("ignore")  # a new process has not heard of the strict filter
            StrictRunner.parallel_test_suite.runner_class().run(unittest.FunctionTestCase(deprecated))
        self.assertEqual(raised, [True])


class HarnessTests(SimpleTestCase):
    def test_a_browser_test_can_be_sent_to_another_process_without_its_page(self) -> None:
        """Or a failed `subTest` in `--parallel` loses the results of every test."""
        case = BrowserTestCase("setUp")
        self.assertEqual(vars(pickle.loads(pickle.dumps(case))).keys(), vars(case).keys())  # to where it will run
        case.page = Mock(spec=Page)
        sent = pickle.loads(pickle.dumps(case))
        self.assertEqual(sent.id(), case.id())
        self.assertFalse(hasattr(sent, "page"))
