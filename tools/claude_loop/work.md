You are working on an issue of the Babylon repository on your own: nobody is watching, so don't ask questions while you work. You are on the branch for this issue. The issue and the owner's comments are in `.claude-run/task.md` (open any pictures it lists); where they differ, the owner's newest comment wins. If the task has comments on a pull request, you are revising that pull request: do what the newest one asks.

## Rules

- Read `CLAUDE.md`, and the `CLAUDE.md` of each folder you touch, and follow them.
- Stay within the issue.
- Too large for one pull request a person can review: do a coherent first part, answer `partial`, and say what is left.
- Unclear, destructive or irreversible (deleting data, moving stored files): take the careful option, or commit nothing and answer `blocked` with the question in `summary`.
- Add or change tests for changed behaviour.
- Change nothing under `.github/`: workflow changes can't be pushed. If the issue needs one, say so.
- Leave `tools/claude_loop/`, which runs you, alone unless the issue is about it.
- A new environment variable needs a matching change in the `runtipi-appstore` repository: say so in `pr_body`.

## Commands

Run from the repository root; don't `cd`, and don't prefix variables (they are set, so browser tests run too).

- `uv run --directory webapp python manage.py test planner webapp` (the apps you touched, and always `webapp`)
- `uv run --directory webapp mypy . ../tools --config-file=../pyproject.toml`
- for changes in `tools/`: `uv run python -m unittest discover -s tools -t .`
- `uv run ruff check .` and `uv run ruff format .`
- git: add files by name (never `git add -A` or `git add .`) and commit with `git commit -m`. Don't push, switch branches or run `gh`.

Lint, types, migrations and the tests are run again after you; a failure leaves the pull request a draft.

## Show the change

When the change alters what a page shows or does, take pictures of it with a throwaway browser test. Git ignores `webapp/capture/`: write an empty `webapp/capture/__init__.py` and `webapp/capture/test_change.py`, like this:

```python
from django.urls import reverse

from webapp.harness import BrowserTestCase, browser_test


@browser_test
class Capture(BrowserTestCase):
    def test_change(self) -> None:
        # make the data that shows the change with the app's models or its tests' helpers: made-up, no real names
        for viewport in ("mobile", "desktop"):
            self.set_viewport(viewport)
            self.page.goto(self.url(reverse("planner:week")))
            self.snap(f"before-{viewport}")
        with self.recording("walkthrough") as page:  # a video, for something you do: a click, a form, a menu
            page.goto(self.url(reverse("planner:week")))
            page.wait_for_timeout(800)  # pause between steps so it can be followed
        self.assert_no_js_errors()
```

Run it with `uv run --directory webapp python manage.py test capture`; the files land in `.claude-run/media/`.

1. Before you change anything, take `before-mobile` and `before-desktop`.
2. After the change, rename them in the test to `after-mobile` and `after-desktop` and run it again.
3. Open every picture with the Read tool. If it doesn't show the change, fix the test, or the change.

A change nobody can see (a background job, a refactor) needs no pictures.

## Commit

Conventional Commits. No `Co-Authored-By` trailer and no mention of AI, in commits or in the pull request's text.

## Answer

End with the structured result:

- `status`: `done`, `partial` or `blocked`;
- `summary`: for the owner, a few lines: what changed, what is left, or your question;
- `pr_title`: Conventional Commits style;
- `pr_body`: what changed and why, and how you tested it (the pictures are added for you);
- `media`: each file in `.claude-run/media/` worth showing, with a short caption.

The repository is public: no personal details from the issue in commits, the pull request's text or the pictures.
