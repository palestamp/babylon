"""One Python everywhere (what checks the code and what runs it), and no new deprecations."""

import re
import tomllib
import warnings
from pathlib import Path

from django.test import SimpleTestCase
from django.utils.deprecation import RemovedInDjango2028Warning

ROOT = Path(__file__).resolve().parents[3]


class PythonVersionTests(SimpleTestCase):
    def test_local_runs_ci_the_checkers_and_the_image_name_the_same_version(self) -> None:
        version = (ROOT / ".python-version").read_text().strip()
        project = tomllib.loads((ROOT / "pyproject.toml").read_text())

        images = re.findall(r"^FROM python:(\d+\.\d+)", (ROOT / "Dockerfile").read_text(), re.MULTILINE)

        self.assertEqual(images, [version, version])
        self.assertEqual(project["project"]["requires-python"], f">={version}")
        self.assertEqual(project["tool"]["mypy"]["python_version"], version)
        self.assertEqual(project["tool"]["ruff"]["target-version"], f"py{version.replace('.', '')}")


class DeprecationTests(SimpleTestCase):
    def test_what_the_next_django_removes_fails_the_run(self) -> None:
        with self.assertRaises(RemovedInDjango2028Warning):
            warnings.warn("going", RemovedInDjango2028Warning, stacklevel=1)
