"""Which apps' tests a change needs: CI runs only those (the `changes` job in `.github/workflows/ci.yaml`).

Reads changed paths (relative to the repository root, one per line) on stdin and prints `GITHUB_OUTPUT` lines:

    tests=planner webapp                         labels for `manage.py test`; empty: no unit tests needed
    coverage=planner                             `coverage run --source` for those tests
    browser=planner.test_browser webapp.test_browser   empty: no browser tests needed
    client=herodotus                             pages built with npm (`clients/<app>`) to check; empty: none
    docker=true                                  empty: the image's inputs (`DOCKER_INPUTS`) did not change

Run from the repository root: `git diff --name-only origin/main...HEAD | python -m tools.affected_apps`;
`--all` selects everything; `--no-browser` leaves browser tests out (pull requests, the nightly run);
`--browser-only` keeps only the browser tests (pushes to main, where the pull request already ran the rest).
Standard library only: CI runs it before `uv sync`.

The rules follow how the apps depend on each other (`ImportRulesTests` in `tools/tests/test_affected_apps.py`
keeps them true): no app imports another, every app imports the project package `webapp`, and the project
imports only the app modules listed in `PROJECT_IMPORTS`.
- A file of an app affects that app, plus the project's own tests, which open every app's pages.
- Browser tests run for an app only when its pages or its browser tests changed (`UI_PATHS`).
- `clients/<app>/` is the source of that app's page: it runs the client's own checks and the app's unit and browser tests.
- Everything else affects every app: the project package, migrations (every test database runs all of them),
  `apps.py`, the modules the project imports, dependencies, CI, and any path not known to be inert (`INERT`).
"""

import sys
from collections.abc import Collection, Iterable
from dataclasses import dataclass, replace
from fnmatch import fnmatch
from pathlib import Path

PROJECT = "webapp"
SOURCE_ROOT = "webapp/"  # where the apps live, relative to the repository root
CLIENT_ROOT = "clients/"  # where the pages built with npm live, one folder per app
BASE_DIR = Path(__file__).resolve().parent.parent / "webapp"  # the Django project

# Paths no test reads (fnmatch patterns, `*` crosses `/`). The Docker job always runs, whatever changed.
INERT = (
    "*.md",
    ".claude/*",
    ".vscode/*",
    ".github/dependabot.yml",
    ".github/workflows/claude-triage.yaml",
    ".github/workflows/claude-work.yaml",
    ".github/workflows/docker-build-push.yaml",
    ".github/workflows/release.yaml",
    ".github/workflows/release-on-label.yaml",
    ".github/workflows/secrets.yaml",
    ".dockerignore",
    ".gitignore",
    ".gitleaks.toml",
    ".mcp.json",
    ".pre-commit-config.yaml",
    "Dockerfile",
    "docker/entrypoint.sh",
    "scripts/*",
    "tools/*",  # CI runs the tools' own tests on every change
)

# What the Docker job checks (build, collectstatic, a healthy non-root container); fnmatch patterns, `*` crosses `/`.
DOCKER_INPUTS = (
    "Dockerfile",
    ".dockerignore",
    "pyproject.toml",
    "uv.lock",
    "docker/entrypoint.sh",
    "webapp/webapp/settings.py",
    "webapp/webapp/storage.py",
    "webapp/webapp/middleware.py",
    "webapp/*/static/*",
    "clients/*",
)

# Inside an app: what every app's tests load (paths relative to the app's folder).
EVERY_APP = ("apps.py", "migrations/*")

# Modules of an app that the project package imports, so every app's tests load them.
PROJECT_IMPORTS = {
    "library": ("models.py",),
}

# Inside an app: what its browser tests exercise.
UI_PATHS = (
    "templates/*",
    "static/*",
    "templatetags/*",
    "views.py",
    "views/*",
    "urls.py",
    "forms.py",
    "browser.py",
    "test_browser/*",
)


@dataclass(frozen=True)
class Affected:
    tests: frozenset[str]
    browser: frozenset[str]
    docker: bool = False
    client: frozenset[str] = frozenset()

    def output(self) -> str:
        apps = sorted(self.tests - {PROJECT})
        return "\n".join(
            [
                f"tests={' '.join([*apps, PROJECT] if self.tests else [])}",
                f"coverage={','.join(apps)}",
                f"browser={' '.join(f'{label}.test_browser' for label in self._browser_labels())}",
                f"client={' '.join(sorted(self.client))}",
                f"docker={'true' if self.docker else ''}",
            ]
        )

    def _browser_labels(self) -> list[str]:
        apps = sorted(app for app in self.browser - {PROJECT} if (BASE_DIR / app / "test_browser").is_dir())
        return [*apps, PROJECT] if self.browser else []


def discover_apps(base: Path = BASE_DIR) -> frozenset[str]:
    """The Django apps of the project: the folders next to `webapp/` that have an `apps.py`."""
    return frozenset(path.parent.name for path in base.glob("*/apps.py") if path.parent.name != PROJECT)


def everything(apps: Collection[str]) -> Affected:
    clients = frozenset(app for app in apps if (BASE_DIR.parent / CLIENT_ROOT / app).is_dir())
    return Affected(frozenset([*apps, PROJECT]), frozenset([*apps, PROJECT]), docker=True, client=clients)


def affected(paths: Iterable[str], apps: Collection[str]) -> Affected:
    paths = [line.strip() for line in paths if line.strip()]
    docker = any(fnmatch(path, pattern) for path in paths for pattern in DOCKER_INPUTS)
    tests: set[str] = set()
    browser: set[str] = set()
    client: set[str] = set()
    for path in paths:
        if any(fnmatch(path, pattern) for pattern in INERT):
            continue
        if path.startswith(CLIENT_ROOT) and (app := path.split("/")[1]) in apps:
            for chosen in (tests, browser, client):
                chosen.add(app)
            continue
        app, _, inner = path.removeprefix(SOURCE_ROOT).partition("/") if path.startswith(SOURCE_ROOT) else ("", "", "")
        if app not in apps or not inner:
            return everything(apps)
        if any(fnmatch(inner, pattern) for pattern in (*EVERY_APP, *PROJECT_IMPORTS.get(app, ()))):
            return everything(apps)
        tests.add(app)
        if any(fnmatch(inner, pattern) for pattern in UI_PATHS):
            browser.add(app)
    # the project's tests open every app's pages (Home, the header, MCP tools), so they follow any app change
    return Affected(
        frozenset(tests | {PROJECT}) if tests else frozenset(),
        frozenset(browser | {PROJECT}) if browser else frozenset(),
        docker,
        frozenset(client),
    )


def main(argv: list[str]) -> None:
    apps = discover_apps()
    result = everything(apps) if "--all" in argv else affected(sys.stdin.read().splitlines(), apps)
    if "--no-browser" in argv:
        result = replace(result, browser=frozenset())
    if "--browser-only" in argv:
        result = replace(result, tests=frozenset(), docker=False, client=frozenset())
    print(result.output())


if __name__ == "__main__":
    main(sys.argv[1:])
