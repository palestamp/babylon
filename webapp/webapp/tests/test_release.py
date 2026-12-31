"""The release the admin's overview names: noted when a new version starts, kept over restarts."""

import tempfile
import tomllib
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest import mock

from django.contrib.auth.models import User
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from webapp.release import Release, current_release, note_path, note_release, running_version

ROOT = Path(__file__).resolve().parents[3]
START = datetime(2026, 3, 1, 12, 0, tzinfo=UTC)


@contextmanager
def running(version: str, now: datetime) -> Iterator[None]:
    with (
        mock.patch("webapp.release.running_version", return_value=version),
        mock.patch("django.utils.timezone.now", return_value=now),
    ):
        yield


class ReleaseCase(SimpleTestCase):
    """A data folder of its own."""

    def setUp(self) -> None:
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(override_settings(DATABASE_PATH=str(Path(folder) / "db.sqlite3")))


class NoteTests(ReleaseCase):
    def test_a_restart_keeps_the_time_and_another_version_renews_it(self) -> None:
        for version, hours, deployed in (
            ("1.0.0", 0, 0),
            ("1.0.0", 5, 0),  # a restart
            ("1.1.0", 7, 7),
            ("1.0.0", 9, 9),  # going back is a deployment too
        ):
            with self.subTest(version=version, hours=hours), running(version, START + timedelta(hours=hours)):
                note_release()
                self.assertEqual(current_release(), Release(version, START + timedelta(hours=deployed)))

    def test_without_a_usable_note_only_the_version_is_known(self) -> None:
        with running("1.0.0", START):
            self.assertEqual(current_release(), Release("1.0.0"))
            for text in ("", "[]", "{}", '{"version": "1.0.0", "deployed_at": "soon"}', '{"version": "1.0.0"}'):
                with self.subTest(text=text):
                    note_path().write_text(text)
                    self.assertEqual(current_release(), Release("1.0.0"))
            note_release()  # the next start repairs it
            self.assertEqual(current_release(), Release("1.0.0", START))

    def test_the_time_of_another_version_is_not_claimed(self) -> None:
        with running("1.0.0", START):
            note_release()
        with running("1.1.0", START):
            self.assertEqual(current_release(), Release("1.1.0"))

    def test_without_a_version_nothing_is_noted(self) -> None:
        with running("", START):
            note_release()
            self.assertFalse(note_path().exists())
            self.assertIsNone(current_release())


class WordingTests(SimpleTestCase):
    def test_only_the_largest_unit(self) -> None:
        for passed, expected in (
            (timedelta(seconds=-5), "just now"),
            (timedelta(seconds=59), "just now"),
            (timedelta(minutes=1), "1 minute ago"),
            (timedelta(hours=2, minutes=50), "2 hours ago"),
            (timedelta(days=2, hours=5), "2 days ago"),
            (timedelta(days=15), "2 weeks ago"),
        ):
            with self.subTest(passed=passed), running("1.0.0", START + passed):
                self.assertEqual(Release("1.0.0", START).deployed_ago.replace("\xa0", " "), expected)
        self.assertEqual(Release("1.0.0").deployed_ago, "")


class VersionTests(SimpleTestCase):
    def setUp(self) -> None:
        running_version.cache_clear()
        self.addCleanup(running_version.cache_clear)

    def test_it_is_the_one_of_the_project(self) -> None:
        project = tomllib.loads((ROOT / "pyproject.toml").read_text())
        self.assertEqual(running_version(), project["project"]["version"])

    def test_the_image_has_the_file_beside_manage_py(self) -> None:
        app = Path(self.enterContext(tempfile.TemporaryDirectory())) / "app"
        app.mkdir()
        with override_settings(BASE_DIR=app):
            self.assertEqual(running_version(), "")
            running_version.cache_clear()
            (app / "pyproject.toml").write_text('[project]\nversion = "9.8.7"\n')
            self.assertEqual(running_version(), "9.8.7")

    def test_the_image_ships_the_version_and_notes_it_at_every_start(self) -> None:
        self.assertIn("\nCOPY pyproject.toml .\n", (ROOT / "Dockerfile").read_text())
        self.assertIn("\npython -m webapp.release ", (ROOT / "docker/entrypoint.sh").read_text())


class OverviewTests(ReleaseCase, TestCase):
    def test_the_overview_says_the_version_and_when_it_was_deployed(self) -> None:
        self.client.force_login(User.objects.create_superuser("owner"))
        index, now = reverse("admin:index"), datetime.now(UTC)

        with running("1.0.0", now):
            self.assertContains(self.client.get(index), '<p class="panel-intro">Babylon 1.0.0</p>', html=True)
        with running("1.0.0", now - timedelta(days=2, hours=3)):
            note_release()
        with running("1.0.0", now):
            page = self.client.get(index)

        self.assertContains(page, "Babylon 1.0.0, deployed <time datetime=")
        self.assertContains(page, ">2\xa0days ago</time>")
