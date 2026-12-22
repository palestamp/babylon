"""The feedback loop's plumbing: an issue is commented on, and a labelled one becomes a pull request.

`.github/workflows/claude-triage.yaml` and `claude-work.yaml` run these modules around Claude: `context` writes what
Claude works from, `publish` posts what came out. Standard library and the `gh` and `git` commands only, so they run
without the project's dependencies, from a copy taken from `main`.
"""
