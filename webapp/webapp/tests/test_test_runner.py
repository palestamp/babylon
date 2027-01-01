"""What the next Django removes fails a test, also in the processes of `--parallel`."""

import unittest
import warnings

from django.test import SimpleTestCase
from django.utils.deprecation import RemovedInDjango2028Warning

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
