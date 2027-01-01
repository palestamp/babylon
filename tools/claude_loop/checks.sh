#!/usr/bin/env bash
# What a change by Claude must pass for its pull request to be ready for review (.github/workflows/claude-work.yaml).
# Run from the repository root; writes {"failed": [names]} to the file given.
set -uo pipefail
out=$1
failed=""

check() {
  local name=$1
  shift
  echo "::group::$name"
  if ! "$@"; then
    failed="$failed$name"$'\n'
    echo "FAILED: $name"
  fi
  echo "::endgroup::"
}

in_webapp() { (cd webapp && "$@"); }

# Claude's throwaway picture tests are not part of the change
rm -rf webapp/capture

committed() {
  # the action puts main's copy of Claude's own config into a pull request's checkout
  local left
  left=$(git status --porcelain -- . ':!.claude' ':!CLAUDE.md' ':!.mcp.json' ':!.claude-run' ':!.claude-pr')
  [ -z "$left" ] || { echo "not committed:"; echo "$left"; return 1; }
}

no_attribution() {
  ! git log origin/main..HEAD --format=%B | grep -iE '^co-authored-by:|generated with \[?claude|noreply@anthropic\.com'
}

lint() { uv run ruff check . && uv run ruff format --check .; }

changed=$(git diff --name-only origin/main...HEAD)
selected=$(printf '%s\n' "$changed" | uv run python -m tools.affected_apps) || failed="${failed}selecting tests"$'\n'
tests=$(printf '%s\n' "$selected" | sed -n 's/^tests=//p')
browser=$(printf '%s\n' "$selected" | sed -n 's/^browser=//p')

check "everything committed" committed
check "no attribution in commits" no_attribution
check "lint" lint
check "types" in_webapp uv run mypy . ../tools --config-file=../pyproject.toml
check "tool tests" uv run python -m unittest discover -s tools -t .
check "migrations" in_webapp uv run python manage.py makemigrations --check --dry-run
# the labels are words: left unquoted on purpose
# shellcheck disable=SC2086
[ -z "$tests" ] || BROWSER_TESTS=0 check "unit tests" in_webapp uv run python manage.py test --parallel 4 $tests
# shellcheck disable=SC2086
[ -z "$browser" ] || BROWSER_TESTS=1 check "browser tests" in_webapp uv run python manage.py test --parallel 4 $browser

printf '%s' "$failed" | jq -R . | jq -s '{failed: .}' > "$out"
cat "$out"
