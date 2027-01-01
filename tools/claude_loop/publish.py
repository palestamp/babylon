"""Post what a Claude run produced: push its branch, open or update the pull request, and tell the owner.

Runs in a job of its own on a fresh runner, from `main`'s copy. What the run left in `OUT` is data: its commits are
pushed without being checked out, and only pictures and videos are attached.

Reads `REPO`, `ISSUE`, `PR` (empty without one), `OUT`, `RUN_URL`, `GH_TOKEN` (the workflow's: comments and labels,
so the owner is notified) and `BOT_TOKEN` (the owner's: the push, the pull request and the uploads, which GitHub
refuses a workflow's token; a pull request opened with it also starts CI).
"""

import json
import os
import re
import subprocess
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from .marks import BLOCKED_LABEL, BRANCH_PREFIX, REPORT_MARKER, WORK_LABEL

MEDIA_NAME = re.compile(r"[a-z0-9][a-z0-9_-]*\.(png|jpg|gif|webp|webm|mp4)")
VIDEOS = (".webm", ".mp4")
MAX_MEDIA_BYTES = 10 * 1024 * 1024  # GitHub's limit for a video on the free plan, and for a picture
MAX_MEDIA = 12
MAX_TEXT = 30_000
TITLE = re.compile(r"(feat|fix|refactor|perf|docs|test|build|ci|chore|style|revert)(\([\w-]+\))?!?: \S.{0,90}")
ATTRIBUTION = re.compile(r"(?im)^.*(co-authored-by:|generated with \[?claude|noreply@anthropic\.com).*(\n|$)")
CODE = re.compile(r"(```.*?```|`[^`\n]*`)", re.DOTALL)
MENTION = re.compile(r"(?<![\w./`-])@[A-Za-z][\w/-]*")


class Shell(Protocol):
    def __call__(
        self, *args: str, bot: bool = False, cwd: Path | None = None, check: bool = True
    ) -> subprocess.CompletedProcess[str]: ...


@dataclass(frozen=True)
class Result:
    status: str  # done, partial or blocked
    summary: str
    title: str
    body: str
    captions: dict[str, str]  # by file name


@dataclass(frozen=True)
class Run:
    repo: str
    issue: int
    pr: int | None
    out: Path
    url: str
    sh: Shell

    @property
    def branch(self) -> str:
        return f"{BRANCH_PREFIX}{self.issue}"

    def say(self, number: int, text: str) -> None:
        """Comment as the workflow, which notifies the owner."""
        body = f"{text}\n\n{REPORT_MARKER}"
        self.sh("gh", "api", f"repos/{self.repo}/issues/{number}/comments", "-f", f"body={body}")

    def label(self, name: str, add: bool) -> None:
        labels = f"repos/{self.repo}/issues/{self.issue}/labels"
        if add:
            self.sh("gh", "api", labels, "-f", f"labels[]={name}")
        else:
            self.sh("gh", "api", "-X", "DELETE", f"{labels}/{name}", check=False)  # it may not be there


def clean(text: str) -> str:
    """Claude's words, without attribution lines and without mentions that would notify someone."""
    parts = CODE.split(ATTRIBUTION.sub("", text)[:MAX_TEXT])
    parts[::2] = [MENTION.sub(r"`\g<0>`", part) for part in parts[::2]]  # the odd parts are code
    return "".join(parts).strip()


def read_json(path: Path) -> dict[str, object]:
    try:
        data = json.loads(path.read_text())
    except OSError, ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def read_result(out: Path) -> Result | None:
    """Claude's answer; None when the run ended without one."""
    data = read_json(out / "result.json")
    status, summary = data.get("status"), data.get("summary")
    if status not in ("done", "partial", "blocked") or not isinstance(summary, str):
        return None
    media = data.get("media")
    captions = {
        str(item["file"]): str(item.get("caption", ""))
        for item in (media if isinstance(media, list) else [])
        if isinstance(item, dict) and "file" in item
    }
    return Result(
        status=str(status),
        summary=clean(summary),
        title=str(data.get("pr_title") or "").strip(),
        body=clean(str(data.get("pr_body") or "")),
        captions=captions,
    )


def failed_checks(out: Path) -> list[str] | None:
    """The checks that failed; None when they did not run."""
    failed = read_json(out / "checks.json").get("failed")
    return [str(name) for name in failed] if isinstance(failed, list) else None


def media_files(folder: Path) -> list[Path]:
    """The pictures and videos the run saved, `before-…` first; anything else is left behind."""
    if not folder.is_dir():
        return []
    files = [
        path
        for path in folder.iterdir()
        if MEDIA_NAME.fullmatch(path.name)
        and path.is_file()
        and not path.is_symlink()
        and 0 < path.stat().st_size <= MAX_MEDIA_BYTES
    ]
    order = {"before": 0, "after": 1}
    return sorted(files, key=lambda path: (order.get(path.name.split("-")[0], 2), path.name))[:MAX_MEDIA]


def alt_text(name: str, captions: dict[str, str]) -> str:
    return re.sub(r"[\[\]|\n]", " ", clean(captions.get(name) or Path(name).stem.replace("-", " ")))


def media_markdown(files: Sequence[Path], captions: dict[str, str]) -> str:
    """Before and after side by side, other pictures one under another, videos each in a paragraph of its own
    (GitHub only plays them there)."""
    pictures = {path.name: path for path in files if path.suffix not in VIDEOS}
    pairs = [
        (name, after)
        for name in pictures
        if name.startswith("before-") and (after := f"after-{name.removeprefix('before-')}") in pictures
    ]
    parts = ["## Screenshots"]
    if pairs:
        rows = [f"| ![{alt_text(a, captions)}](./{a}) | ![{alt_text(b, captions)}](./{b}) |" for a, b in pairs]
        parts.append("\n".join(["| Before | After |", "| --- | --- |", *rows]))
    paired = {name for pair in pairs for name in pair}
    alone = [(name, alt_text(name, captions)) for name in pictures if name not in paired]
    parts.extend(f"{alt}:\n\n![{alt}](./{name})" for name, alt in alone)
    videos = [path.name for path in files if path.suffix in VIDEOS]
    parts.extend(f"{alt_text(name, captions)}:\n\n![](./{name})" for name in videos)
    return "\n\n".join(parts)


def printed_url(output: str) -> str:
    urls = re.findall(r"^https://github\.com/\S+$", output, re.MULTILINE)
    return str(urls[-1]) if urls else ""


def post_with_media(
    run: Run, command: Sequence[str], text: str, files: Sequence[Path], captions: dict[str, str]
) -> str:
    """Run a `gh` command that takes a body and attachments, without them if the uploads are refused.
    Returns the URL it printed."""
    if files:
        folder = files[0].parent
        (folder / "body.md").write_text(f"{text}\n\n{media_markdown(files, captions)}\n")
        attach = [f"--attach=./{path.name}" for path in files]
        done = run.sh(*command, "--body-file=body.md", *attach, bot=True, cwd=folder, check=False)
        if url := printed_url(done.stdout):  # printed even when only some uploads failed
            if done.returncode:
                print(done.stderr)
            return url
        print(done.stderr)
        text += f"\n\nThe screenshots could not be uploaded; they are in [the run's artifact]({run.url})."
    run.out.mkdir(parents=True, exist_ok=True)
    body = run.out / "body.md"
    body.write_text(f"{text}\n")
    return printed_url(run.sh(*command, f"--body-file={body}", bot=True).stdout)


def checks_line(run: Run, failed: list[str] | None) -> str:
    if failed is None:
        return f"**The checks did not run** ([log]({run.url}))."
    if failed:
        return f"**Failed checks:** {', '.join(failed)} ([log]({run.url}))."
    return f"Lint, types, migrations and the affected apps' unit and browser tests passed ([log]({run.url}))."


def draft_reason(result: Result | None, failed: list[str] | None) -> str:
    """Why the pull request is not ready to merge; empty when it is."""
    if result is None:
        return "the run stopped before it finished"
    if result.status == "blocked":
        return "it has a question"
    if failed is None:
        return "the checks did not run"
    if failed:
        return f"these checks failed: {', '.join(failed)}"
    if result.status == "partial":
        return "it covers only part of the issue"
    return ""


def open_pull_request(run: Run) -> int | None:
    owner = run.repo.split("/")[0]
    found = run.sh("gh", "api", f"repos/{run.repo}/pulls?state=open&head={owner}:{run.branch}", "--jq", ".[0].number")
    return int(found.stdout) if found.stdout.strip() else None


def push(run: Run, new_branch: bool) -> None:
    ref = f"refs/heads/{run.branch}"
    run.sh("git", "fetch", str(run.out / "commits.bundle"), f"+{ref}:{ref}")
    # with no open pull request a branch of this name is left over from a merged or closed one: overwrite it
    refspec = f"{'+' if new_branch else ''}{ref}:{ref}"
    helper = ["-c", "credential.helper=", "-c", "credential.helper=!gh auth git-credential"]
    run.sh("git", *helper, "push", f"https://github.com/{run.repo}.git", refspec, bot=True)


def issue_title(run: Run) -> str:
    return run.sh("gh", "api", f"repos/{run.repo}/issues/{run.issue}", "--jq", ".title").stdout.strip()


def create_pull_request(run: Run, result: Result | None, failed: list[str] | None, reason: str) -> None:
    title = result.title if result and TITLE.fullmatch(result.title) else clean(f"fix: {issue_title(run)}")[:100]
    closes = "Closes" if result and result.status == "done" else "Part of"
    body = [result.body or result.summary if result else "", f"{closes} #{run.issue}", checks_line(run, failed)]
    command = ["gh", "pr", "create", f"--repo={run.repo}", "--base=main", f"--head={run.branch}", f"--title={title}"]
    command += ["--label=release", *(["--draft"] if reason else [])]
    files = media_files(run.out / "media")
    text = "\n\n".join([*filter(None, body), REPORT_MARKER])
    url = post_with_media(run, command, text, files, result.captions if result else {})
    if reason:
        run.say(run.issue, f"Draft pull request, because {reason}: {url}\n\nComment `@claude …` on it to go on.")
    else:
        run.say(run.issue, f"Pull request ready: {url}")


def update_pull_request(run: Run, pr: int, result: Result | None, failed: list[str] | None, reason: str) -> None:
    text = "\n\n".join([result.summary if result else "The run stopped.", checks_line(run, failed), REPORT_MARKER])
    command = ["gh", "pr", "comment", str(pr), f"--repo={run.repo}"]
    url = post_with_media(run, command, text, media_files(run.out / "media"), result.captions if result else {})
    # already in the wanted state is an error to `gh`, and fine here
    run.sh("gh", "pr", "ready", str(pr), f"--repo={run.repo}", *(["--undo"] if reason else []), bot=True, check=False)
    run.say(pr, f"Revised{f', still a draft because {reason}' if reason else ''}: {url}")


def publish(run: Run) -> None:
    result = read_result(run.out)
    run.label(WORK_LABEL, add=False)
    run.label(BLOCKED_LABEL, add=False)
    if result and result.status == "blocked":
        run.label(BLOCKED_LABEL, add=True)
    again = "comment `@claude …` here" if run.pr else 'move its card to "Working on", or add the `claude` label'
    if not (run.out / "commits.bundle").is_file():
        where = run.pr or run.issue
        if result is None:
            run.say(where, f"The run failed and changed nothing ([log]({run.url})). To try again, {again}.")
        elif result.status == "blocked":
            run.say(where, f"{result.summary}\n\nAnswer in a comment, then {again}.")
        else:
            run.say(where, f"{result.summary}\n\nNothing was changed ([log]({run.url})).")
        return
    pr = run.pr or open_pull_request(run)
    push(run, new_branch=pr is None)
    failed = failed_checks(run.out)
    reason = draft_reason(result, failed)
    if pr is None:
        create_pull_request(run, result, failed, reason)
    else:
        update_pull_request(run, pr, result, failed, reason)


def shell(workflow_token: str, bot_token: str) -> Shell:
    def run(
        *args: str, bot: bool = False, cwd: Path | None = None, check: bool = True
    ) -> subprocess.CompletedProcess[str]:
        env = {**os.environ, "GH_TOKEN": bot_token if bot else workflow_token}
        done = subprocess.run(args, env=env, cwd=cwd, capture_output=True, text=True, check=False)
        if check and done.returncode:
            print(done.stdout, done.stderr)
            done.check_returncode()
        return done

    return run


def main() -> None:
    run = Run(
        repo=os.environ["REPO"],
        issue=int(os.environ["ISSUE"]),
        pr=int(os.environ.get("PR") or 0) or None,
        out=Path(os.environ["OUT"]).resolve(),
        url=os.environ["RUN_URL"],
        sh=shell(os.environ["GH_TOKEN"], os.environ["BOT_TOKEN"]),
    )
    try:
        publish(run)
    except Exception:
        run.say(run.pr or run.issue, f"Posting the result of the run failed ([log]({run.url})).")
        raise


if __name__ == "__main__":
    main()
