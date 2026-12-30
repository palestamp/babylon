"""CI runs only the tests a change needs (`tools/affected_apps.py`); these keep that choice right."""

import ast
import contextlib
import io
import unittest
from pathlib import Path
from unittest import mock

from tools import affected_apps
from tools.affected_apps import BASE_DIR, PROJECT, PROJECT_IMPORTS, affected, discover_apps, everything

APPS = frozenset({"herodotus", "lexicon", "library", "planner", "tasks", "training"})


def select(*paths: str) -> affected_apps.Affected:
    return affected(paths, APPS)


class SelectionTests(unittest.TestCase):
    def test_a_change_inside_one_app_runs_that_app_and_the_project_tests(self) -> None:
        result = select("webapp/planner/services/editing.py")

        self.assertEqual(result.tests, {"planner", PROJECT})
        self.assertEqual(result.browser, set())

    def test_a_page_change_also_runs_that_apps_browser_tests(self) -> None:
        for path in (
            "webapp/training/templates/training/home.html",
            "webapp/training/static/training/css/training.css",
            "webapp/library/views/books.py",
            "webapp/planner/views.py",
            "webapp/library/test_browser/test_books.py",
        ):
            with self.subTest(path=path):
                app = path.split("/")[1]
                self.assertEqual(select(path).browser, {app, PROJECT})

    def test_a_change_to_a_page_built_with_npm_checks_it_and_runs_its_app(self) -> None:
        result = select("clients/herodotus/src/app/main.ts")

        self.assertEqual(result.tests, {"herodotus", PROJECT})
        self.assertEqual(result.browser, {"herodotus", PROJECT})
        self.assertEqual(result.client, {"herodotus"})
        self.assertTrue(result.docker)
        self.assertEqual(select("webapp/herodotus/views.py").client, set())
        self.assertEqual(select("clients/unknown/main.ts"), everything(APPS))

    def test_changes_in_two_apps_run_both(self) -> None:
        result = select("webapp/planner/models.py", "webapp/training/templates/training/home.html")

        self.assertEqual(result.tests, {"planner", "training", PROJECT})
        self.assertEqual(result.browser, {"training", PROJECT})

    def test_what_every_app_loads_runs_everything(self) -> None:
        for path in (
            "webapp/webapp/settings.py",
            "webapp/webapp/templates/app_base.html",
            "webapp/manage.py",
            "webapp/planner/migrations/0015_something.py",
            "webapp/training/apps.py",
            "webapp/library/models.py",
            "pyproject.toml",
            "uv.lock",
            ".github/workflows/ci.yaml",
            "some/new/file.txt",
        ):
            with self.subTest(path=path):
                self.assertEqual(select(path), everything(APPS))

    def test_documentation_and_tooling_run_nothing(self) -> None:
        result = select(
            "README.md",
            "CLAUDE.md",
            ".claude/settings.json",
            "Dockerfile",
            ".github/dependabot.yml",
            ".github/workflows/claude-work.yaml",
            "tools/claude_loop/publish.py",
            "scripts/dev-reset.sh",
            "",
        )

        self.assertEqual(result.tests, set())
        self.assertEqual(result.browser, set())

    def test_output_lines_for_the_workflow(self) -> None:
        self.assertEqual(
            select("webapp/training/views.py", "webapp/planner/services/editing.py").output().splitlines(),
            [
                "tests=planner training webapp",
                "coverage=planner,training",
                "browser=training.test_browser webapp.test_browser",
                "client=",
                "docker=",
            ],
        )
        self.assertEqual(
            select("README.md").output().splitlines(), ["tests=", "coverage=", "browser=", "client=", "docker="]
        )

    def test_everything_runs_every_app(self) -> None:
        self.assertEqual(
            everything(APPS).output().splitlines(),
            [
                "tests=herodotus lexicon library planner tasks training webapp",
                "coverage=herodotus,lexicon,library,planner,tasks,training",
                "browser=herodotus.test_browser lexicon.test_browser library.test_browser planner.test_browser"
                " tasks.test_browser training.test_browser webapp.test_browser",
                "client=herodotus",
                "docker=true",
            ],
        )

    def test_the_docker_job_runs_only_when_the_images_inputs_change(self) -> None:
        for path in (
            "Dockerfile",
            ".dockerignore",
            "docker/entrypoint.sh",
            "webapp/webapp/settings.py",
            "webapp/library/static/library/js/sortable.min.js",
            "uv.lock",
        ):
            with self.subTest(path=path):
                self.assertTrue(select(path).docker)
        for path in ("webapp/planner/services/editing.py", "webapp/training/templates/training/home.html", "README.md"):
            with self.subTest(path=path):
                self.assertFalse(select(path).docker)

    def test_a_dockerfile_change_alone_runs_no_tests(self) -> None:
        result = select("Dockerfile")

        self.assertEqual((result.tests, result.browser, result.docker), (frozenset(), frozenset(), True))


class CommandLineTests(unittest.TestCase):
    def run_main(self, argv: list[str], stdin: str) -> list[str]:
        out = io.StringIO()
        with mock.patch("sys.stdin", io.StringIO(stdin)), contextlib.redirect_stdout(out):
            affected_apps.main(argv)
        return out.getvalue().splitlines()

    def test_no_browser_keeps_the_unit_tests_and_drops_the_browser_tests(self) -> None:
        lines = self.run_main(["--no-browser"], "webapp/training/views.py\n")

        self.assertIn("tests=training webapp", lines)
        self.assertIn("browser=", lines)

    def test_browser_only_keeps_only_the_browser_tests(self) -> None:
        lines = self.run_main(["--browser-only"], "clients/herodotus/src/app/main.ts\nDockerfile\n")

        browser = "browser=herodotus.test_browser webapp.test_browser"
        self.assertEqual(lines, ["tests=", "coverage=", browser, "client=", "docker="])

    def test_all_selects_everything(self) -> None:
        self.assertEqual(self.run_main(["--all"], ""), everything(discover_apps()).output().splitlines())

    def test_apps_are_found_in_the_project(self) -> None:
        self.assertEqual(discover_apps(), APPS)


def imports_of(folder: Path) -> set[tuple[Path, str]]:
    """(file, dotted name) for every absolute import in a folder: `from a.b import c` gives `a.b.c`."""
    found: set[tuple[Path, str]] = set()
    for path in folder.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.ImportFrom) and node.module and not node.level:
                found.update((path, f"{node.module}.{alias.name}") for alias in node.names)
            elif isinstance(node, ast.Import):
                found.update((path, alias.name) for alias in node.names)
    return found


class ImportRulesTests(unittest.TestCase):
    """The selection is right only while these hold: change the rules in `affected_apps` along with them."""

    base = BASE_DIR

    def test_no_app_imports_another(self) -> None:
        offenders = [
            f"{path.relative_to(self.base)} imports {module}"
            for app in sorted(discover_apps())
            for path, module in imports_of(self.base / app)
            if "migrations" not in path.parts and module.split(".")[0] in discover_apps() - {app}
        ]
        self.assertEqual(offenders, [])

    def test_the_project_imports_only_the_app_modules_listed(self) -> None:
        listed = {f"{app}.{name.removesuffix('.py')}" for app, names in PROJECT_IMPORTS.items() for name in names}
        project = self.base / PROJECT
        offenders = [
            f"{path.relative_to(self.base)} imports {module}"
            for path, module in imports_of(project)
            if "tests" not in path.relative_to(project).parts
            and module.split(".")[0] in discover_apps()
            and not any(module == name or module.startswith(f"{name}.") for name in listed)
        ]
        self.assertEqual(offenders, [])
