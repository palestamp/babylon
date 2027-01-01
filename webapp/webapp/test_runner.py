"""The test run fails on what the next Django removes."""

import unittest
import warnings
from typing import Any

from django.test.runner import DiscoverRunner, ParallelTestSuite, RemoteTestRunner
from django.utils.deprecation import RemovedInDjango2028Warning


def _strict() -> None:
    warnings.filterwarnings("error", category=RemovedInDjango2028Warning)


class _Strict(unittest.TextTestRunner):
    def run(self, test: Any) -> Any:
        def strictly(result: unittest.TestResult) -> None:
            _strict()  # here, as `run` has just set the warning filters of its own
            test(result)

        return super().run(strictly)  # type: ignore[arg-type]  # it only calls what it runs


class _StrictRemote(RemoteTestRunner):
    """What runs the tests in each process of `--parallel`, which has warning filters of its own."""

    def run(self, test: Any) -> Any:
        with warnings.catch_warnings():
            _strict()
            return super().run(test)


class _StrictParallelSuite(ParallelTestSuite):
    runner_class = _StrictRemote


class StrictRunner(DiscoverRunner):
    test_runner = _Strict
    parallel_test_suite = _StrictParallelSuite

    def run_tests(self, *args: Any, **kwargs: Any) -> int:
        with warnings.catch_warnings():
            _strict()  # also while the test databases are made
            return super().run_tests(*args, **kwargs)
