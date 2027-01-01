"""Names the steps of the loop share."""

TRIAGE_MARKER = "<!-- claude-triage -->"  # hidden in our first comment on an issue
REPORT_MARKER = "<!-- claude-report -->"  # hidden in what a run says about itself
ACTIONS_BOT = "github-actions[bot]"  # who a workflow's own token posts as

BRANCH_PREFIX = "claude/issue-"
WORK_LABEL = "claude"  # asks for a pull request; taken off after each run, so adding it again runs again
OPUS_LABEL = "claude-opus"  # asks for it too, with the larger model; stays, and later runs keep the model
BLOCKED_LABEL = "claude-blocked"  # a run asked a question
WORKING_LABEL = "claude-working"  # its card is in "Working on" and a run was started for that
TRIGGER_LABELS = (WORK_LABEL, OPUS_LABEL)

BOARD_NUMBER = 4  # github.com/users/<owner>/projects/4
TODO, CONSIDERING, WORKING = "To-do", "Considering", "Working on"  # its columns, by their names there

SONNET = "claude-sonnet-5-6"
OPUS = "claude-opus-5-6"
