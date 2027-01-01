"""One look at a repository's default branch."""

from datetime import UTC, datetime
from functools import partial

from temporalio import activity

from ...schema import MainState
from ...scm import revert
from .. import main_health
from .common import blocking, github, open_store, repo_url


@activity.defn
@blocking
def look_at_main(state: MainState) -> MainState:
    gh = github()
    opener = partial(revert.open_revert, gh, repo_url(state.repo), gh.token(state.repo))
    seen = main_health.look(gh, state, datetime.now(UTC), opener)
    open_store().main(seen)
    return seen
