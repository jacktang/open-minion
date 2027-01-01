"""All I/O of the workflows. Each activity is safe to retry."""

from .approval import observe_pr
from .checks import cancel_checks, poll_checks, run_inner_checks
from .merge import look_at_main
from .pull_request import post_findings, prepare_followup, publish, reply
from .records import (
    issue_spent,
    record_approval,
    record_checks,
    record_event,
    record_findings,
    record_state,
    record_task,
    record_usage,
    save_artifact,
)
from .repo import (
    cleanup,
    commit_and_push,
    prepare,
    push_base,
    push_commit,
    read_diff,
    reset_checkout,
    restore_and_push,
)

ALL = [
    look_at_main,
    observe_pr,
    record_approval,
    record_task,
    record_state,
    record_event,
    prepare,
    prepare_followup,
    reply,
    cancel_checks,
    push_base,
    commit_and_push,
    restore_and_push,
    read_diff,
    record_findings,
    post_findings,
    poll_checks,
    run_inner_checks,
    push_commit,
    reset_checkout,
    record_checks,
    record_usage,
    issue_spent,
    save_artifact,
    publish,
    cleanup,
]
