#!/usr/bin/env bash
# Works through the issues listed in the tracking issue one by one with headless Claude Code:
# worktree -> claude -p -> local gate -> PR -> wait for CI -> squash-merge.
# Usage: scripts/claude-issues.sh [--dry-run] [--limit N] [--only NUMBER]
# Stop gracefully between issues with: touch .claude-run/STOP
set -uo pipefail

TRACKING_ISSUE=105
BLOCKED_LABEL=claude-blocked
TIMEOUT=5400  # seconds
MAX_TURNS=150
GATE_FIX_ATTEMPTS=3  # Claude fix rounds after a failing gate before giving up
ALLOWED_TOOLS="Read Edit Write Glob Grep Bash(uv run:*) Bash(git add:*) Bash(git commit:*) Bash(git status:*) Bash(git diff:*) Bash(git log:*) Bash(gh issue view:*)"

DRY_RUN=0 LIMIT=0 ONLY=""
while [[ $# -gt 0 ]]; do
  case $1 in
    --dry-run) DRY_RUN=1 ;;
    --limit) LIMIT=$2; shift ;;
    --only) ONLY=$2; shift ;;
    *) echo "unknown argument: $1" >&2; exit 2 ;;
  esac
  shift
done

if command -v timeout >/dev/null; then TIMEOUT_CMD=timeout
elif command -v gtimeout >/dev/null; then TIMEOUT_CMD=gtimeout
else TIMEOUT_CMD=perl_timeout; perl_timeout() { local secs=$1; shift; perl -e 'alarm shift; exec @ARGV' "$((secs))" "$@"; }; fi

REPO_ROOT=$(git rev-parse --show-toplevel)
RUN_DIR=$REPO_ROOT/.claude-run
WT_ROOT=$(dirname "$REPO_ROOT")/babylon-wt
PROMPT_TEMPLATE=$REPO_ROOT/.claude/prompts/work-issue.md
mkdir -p "$RUN_DIR" "$WT_ROOT"
cd "$REPO_ROOT"

queue() {
  if [[ -n $ONLY ]]; then echo "$ONLY"; return; fi
  gh issue view "$TRACKING_ISSUE" --json body --jq .body \
    | grep -oE '^- \[ \] #[0-9]+' | grep -oE '[0-9]+$'
}

skip_reason() {
  local n=$1 info
  info=$(gh issue view "$n" --json state,labels --jq '[.state, ([.labels[].name] | join(","))] | @tsv') || { echo "unreadable"; return; }
  [[ $info == CLOSED* ]] && { echo "closed"; return; }
  [[ $info == *"$BLOCKED_LABEL"* ]] && { echo "labelled $BLOCKED_LABEL"; return; }
  [[ -n $(gh pr list --head "claude/issue-$n" --state open --json number --jq '.[].number') ]] && { echo "open PR exists"; return; }
  return 0
}

render_prompt() {
  N=$1 TITLE=$2 BODY=$3 python3 -I - "$PROMPT_TEMPLATE" <<'PY'
import os, sys
text = open(sys.argv[1]).read()
for key in ("NUMBER", "TITLE", "BODY"):
    text = text.replace("{{%s}}" % key, os.environ[{"NUMBER": "N"}.get(key, key)])
print(text)
PY
}

block() {  # block <issue> <reason>
  local n=$1 reason=$2
  echo "  BLOCKED: $reason"
  gh label create "$BLOCKED_LABEL" --color B60205 >/dev/null 2>&1 || true
  gh issue edit "$n" --add-label "$BLOCKED_LABEL" >/dev/null
  gh issue comment "$n" --body "Automated run stopped: $reason" >/dev/null
}

cleanup_worktree() {
  git worktree remove --force "$1" >/dev/null 2>&1 || true
  git branch -D "claude/issue-$2" >/dev/null 2>&1 || true
}

gate() {  # gate <worktree>; local checks, since CI runs browser tests only after the merge
  local wt=$1
  ( cd "$wt/webapp" || exit 1
    export DJANGO_DEVELOPMENT=1
    uv run mypy . --config-file=../pyproject.toml || exit 1
    uv run python manage.py test library || exit 1
    if git diff --name-only origin/main...HEAD | grep -qE '(templates/|static/|test_browser)'; then
      BROWSER_TESTS=1 uv run python manage.py test library.test_browser || exit 1
    fi )
}

gate_with_fixes() {  # gate_with_fixes <worktree> <issue> <log>; run the gate, on failure let Claude fix it, commit and push each round, repeat
  local wt=$1 n=$2 log=$3 attempt out session_id before after
  out=$(mktemp)
  for (( attempt = 0; attempt <= GATE_FIX_ATTEMPTS; attempt++ )); do
    if gate "$wt" >"$out" 2>&1; then cat "$out" >>"$log"; rm -f "$out"; return 0; fi
    cat "$out" >>"$log"
    (( attempt == GATE_FIX_ATTEMPTS )) && break
    echo "  gate failed; fix attempt $((attempt + 1))/$GATE_FIX_ATTEMPTS"
    before=$(git -C "$wt" rev-parse HEAD)$(git -C "$wt" status --porcelain)
    session_id=$(grep -o '"session_id":"[^"]*"' "$log" | tail -1 | cut -d'"' -f4)
    ( cd "$wt" && $TIMEOUT_CMD "$TIMEOUT" claude -p "The local checks (mypy, tests) failed on your branch for issue #$n. Fix the failures, then commit (no push). Output tail:"$'\n'"$(tail -150 "$out")" \
        ${session_id:+--resume "$session_id"} --permission-mode acceptEdits --allowedTools "$ALLOWED_TOOLS" \
        --max-turns 60 --output-format stream-json --verbose ) >>"$log" 2>&1
    after=$(git -C "$wt" rev-parse HEAD)$(git -C "$wt" status --porcelain)
    [[ $before == "$after" ]] && { echo "  Claude changed nothing; giving up"; break; }
    if [[ -n $(git -C "$wt" status --porcelain -- . ':!.claude-run') ]]; then  # Claude left changes uncommitted
      git -C "$wt" add -A -- . ':!.claude-run'
      git -C "$wt" commit -q -m "fix: address failing local checks for #$n (attempt $((attempt + 1)))" >>"$log" 2>&1
    fi
    git -C "$wt" push -q >>"$log" 2>&1 || echo "  push after fix attempt $((attempt + 1)) failed"
  done
  rm -f "$out"
  return 1
}

work_issue() {  # work_issue <issue>; echoes nothing, sets RESULT_STATUS / RESULT_URL
  local n=$1 wt=$WT_ROOT/issue-$n log=$RUN_DIR/issue-$n.log
  RESULT_STATUS=failed RESULT_URL=-
  local title body
  title=$(gh issue view "$n" --json title --jq .title)
  body=$(gh issue view "$n" --json body --jq .body)
  echo "== #$n $title"

  cleanup_worktree "$wt" "$n"
  git fetch -q origin main || { RESULT_STATUS=fetch-failed; return; }
  git worktree add -q "$wt" -b "claude/issue-$n" origin/main || { RESULT_STATUS=worktree-failed; return; }
  mkdir -p "$wt/.claude-run"
  ( cd "$wt/webapp" && DJANGO_DEVELOPMENT=1 uv sync -q && DJANGO_DEVELOPMENT=1 uv run python manage.py migrate -v 0 ) >>"$log" 2>&1

  local prompt
  prompt=$(render_prompt "$n" "$title" "$body")
  ( cd "$wt" && $TIMEOUT_CMD "$TIMEOUT" claude -p "$prompt" --permission-mode acceptEdits \
      --allowedTools "$ALLOWED_TOOLS" --max-turns "$MAX_TURNS" \
      --output-format stream-json --verbose ) >"$log" 2>&1
  local session_id
  session_id=$(grep -o '"session_id":"[^"]*"' "$log" | tail -1 | cut -d'"' -f4)

  local result=$wt/.claude-run/result.json status summary pr_title pr_body
  if [[ ! -f $result ]]; then block "$n" "Claude produced no result.json (see log)"; RESULT_STATUS=blocked; cleanup_worktree "$wt" "$n"; return; fi
  status=$(jq -r .status "$result"); summary=$(jq -r .summary "$result")
  pr_title=$(jq -r .pr_title "$result"); pr_body=$(jq -r .pr_body "$result")

  if [[ $status == blocked ]]; then block "$n" "$summary"; RESULT_STATUS=blocked; cleanup_worktree "$wt" "$n"; return; fi
  if [[ -z $(git -C "$wt" log origin/main..HEAD --oneline) ]]; then block "$n" "no commits were produced"; RESULT_STATUS=blocked; cleanup_worktree "$wt" "$n"; return; fi

  # Open the PR before the local gate so the work is never lost; failing checks are fixed afterwards, pushing every round.
  local closes="Closes #$n"
  [[ $status == partial ]] && closes="Part of #$n"
  git -C "$wt" push -q -u origin "claude/issue-$n" || { RESULT_STATUS=push-failed; return; }
  RESULT_URL=$(cd "$wt" && gh pr create --base main --head "claude/issue-$n" --title "$pr_title" \
    --body "$pr_body"$'\n\n'"$closes"$'\n\n'"🤖 Generated with [Claude Code](https://claude.com/claude-code)")
  echo "  PR: $RESULT_URL"

  if ! gate_with_fixes "$wt" "$n" "$log"; then
    block "$n" "local gate (mypy/tests) still failing after $GATE_FIX_ATTEMPTS fix attempts; PR left open: $RESULT_URL"
    RESULT_STATUS=gate-failed; cleanup_worktree "$wt" "$n"; return
  fi

  if ! gh pr checks "$RESULT_URL" --watch --fail-fast >>"$log" 2>&1; then
    echo "  CI failed; asking Claude to fix once"
    local failed
    failed=$(gh run list --branch "claude/issue-$n" --limit 1 --json databaseId --jq '.[0].databaseId' \
      | xargs -I{} gh run view {} --log-failed 2>&1 | tail -150)
    ( cd "$wt" && $TIMEOUT_CMD "$TIMEOUT" claude -p "CI failed on the PR for issue #$n. Fix it, commit (no push). Failed log tail:"$'\n'"$failed" \
        ${session_id:+--resume "$session_id"} --permission-mode acceptEdits --allowedTools "$ALLOWED_TOOLS" \
        --max-turns 60 --output-format stream-json --verbose ) >>"$log" 2>&1
    if ! gate_with_fixes "$wt" "$n" "$log" || ! git -C "$wt" push -q; then
      block "$n" "CI failed and the automatic fix did not pass; PR left open: $RESULT_URL"; RESULT_STATUS=ci-failed; return
    fi
    sleep 15
    if ! gh pr checks "$RESULT_URL" --watch --fail-fast >>"$log" 2>&1; then
      block "$n" "CI still failing after one fix attempt; PR left open: $RESULT_URL"; RESULT_STATUS=ci-failed; return
    fi
  fi

  # No --delete-branch: gh would try to delete the local branch while the worktree has it checked out.
  gh pr merge "$RESULT_URL" --squash >>"$log" 2>&1
  if [[ $(gh pr view "$RESULT_URL" --json state --jq .state) == MERGED ]]; then
    RESULT_STATUS=merged-$status
    git push -q origin --delete "claude/issue-$n" >>"$log" 2>&1 || true
  else
    RESULT_STATUS=merge-failed
  fi
  cleanup_worktree "$wt" "$n"
}

QUEUE=()
while read -r n; do
  [[ -z $n ]] && continue
  reason=$(skip_reason "$n")
  if [[ -z $reason ]]; then QUEUE+=("$n"); else echo "skip #$n: $reason"; fi
done < <(queue)
echo "queue: ${QUEUE[*]:-<empty>}"
[[ $DRY_RUN == 1 || ${#QUEUE[@]} == 0 ]] && exit 0

SUMMARY=()
done_count=0
for n in "${QUEUE[@]}"; do
  [[ -e $RUN_DIR/STOP ]] && { echo "STOP file found, exiting"; break; }
  (( LIMIT > 0 && done_count >= LIMIT )) && break
  work_issue "$n"
  SUMMARY+=("#$n	$RESULT_STATUS	$RESULT_URL")
  done_count=$((done_count + 1))
  case $RESULT_STATUS in merge-failed|ci-failed|fetch-failed|push-failed) echo "stopping: $RESULT_STATUS leaves the repo in a state needing attention"; break ;; esac
done

echo; echo "issue	status	pr"
printf '%s\n' ${SUMMARY[@]+"${SUMMARY[@]}"}
