"""Cloudflare Workers Builds. The only module of `ci` that knows about it.

Written from Cloudflare's documentation and not yet run against an account. The lines marked
ASSUMED are not in the documentation that was read: check them against real responses.
"""

import logging
import os
from pathlib import Path

import httpx

from ..schema import Check, PrLoopConfig, VerifyResult
from ..scm import checkout
from .base import LOG_TAIL_CHARS

log = logging.getLogger(__name__)
API = "https://api.cloudflare.com/client/v4"
SCRIPT = ".minion/ci.sh"  # agents cannot write it
BUILD_COMMAND = f"bash {SCRIPT}"
NO_PREVIEW = ("true", ":")  # preview commands that deploy nothing
CHECK = "cloudflare-build"
BUILD_PAGES = 4
LOG_PAGES = 20
# ASSUMED: the values of `build_outcome`. Anything else counts as not passed.
PASSED = ("success",)
FAILED = ("fail", "failure")


class CloudflareError(RuntimeError):
    """The API refused the request, or the worker is not set up. A retry cannot help."""


def allowed_workers() -> list[str]:
    """Whose builds and logs the worker may read. A repository only picks among these."""
    listed = os.environ.get("MINION_CLOUDFLARE_WORKERS", "")
    return [name.strip() for name in listed.split(",") if name.strip()]


class Cloudflare:
    """The few Builds API calls Minion needs. The token stays on the worker."""

    def __init__(self, transport: httpx.BaseTransport | None = None):
        self.transport = transport

    def _call(self, method: str, path: str, **kwargs) -> dict:
        account = os.environ.get("CLOUDFLARE_ACCOUNT_ID")
        token = os.environ.get("CLOUDFLARE_API_TOKEN")
        if not (account and token):
            raise CloudflareError("CLOUDFLARE_ACCOUNT_ID and CLOUDFLARE_API_TOKEN are not set")
        with httpx.Client(
            base_url=f"{os.environ.get('MINION_CLOUDFLARE_API', API)}/accounts/{account}",
            headers={"Authorization": f"Bearer {token}"},
            timeout=30,
            transport=self.transport,
        ) as http:
            response = http.request(method, path, **kwargs)
        status = response.status_code
        # The path holds the account ID, so it stays out of the message.
        if 400 <= status < 500 and status != 429:
            raise CloudflareError(f"Cloudflare returned {status}; check the token and the Worker")
        if status >= 300:
            raise RuntimeError(f"Cloudflare returned {status}")  # worth another try
        return response.json()

    def tag(self, worker: str) -> str:
        """The Builds API names a Worker by its tag, not by its name."""
        if worker not in allowed_workers():
            raise CloudflareError(f"Worker {worker!r} is not in MINION_CLOUDFLARE_WORKERS")
        for script in self._call("GET", "/workers/scripts")["result"]:
            if script.get("id") == worker:
                return script["tag"]
        raise CloudflareError(f"there is no Worker {worker!r} in the account")

    def settings(self, tag: str) -> dict:
        return self._call("GET", f"/builds/workers/{tag}")["result"] or {}

    def builds(self, tag: str) -> list[dict]:
        found: list[dict] = []
        for page in range(1, BUILD_PAGES + 1):
            # ASSUMED: newest first, paged with `page` and `per_page`.
            params = {"page": page, "per_page": 50}
            batch = self._call("GET", f"/builds/workers/{tag}/builds", params=params)["result"]
            found += batch or []
            if len(batch or []) < 50:
                break
        return found

    def log(self, build_id: str) -> str:
        """The end of a build's log."""
        lines: list[str] = []
        cursor = None
        for _ in range(LOG_PAGES):
            params = {"cursor": cursor} if cursor else {}
            path = f"/builds/builds/{build_id}/logs"
            result = self._call("GET", path, params=params)["result"]
            # ASSUMED: {"lines": [[time, text], ...], "cursor": ..., "truncated": ...}
            if not isinstance(result, dict) or "lines" not in result:
                return str(result)[-LOG_TAIL_CHARS:]
            lines += [str(x[-1] if isinstance(x, list) else x) for x in result["lines"]]
            cursor = result.get("cursor")
            if not (result.get("truncated") and cursor):
                break
        return "\n".join(lines)[-LOG_TAIL_CHARS:]

    def cancel(self, build_id: str) -> None:
        self._call("PUT", f"/builds/builds/{build_id}/cancel")


def _commit(build: dict) -> str:
    return (build.get("build_trigger_metadata") or {}).get("commit_hash") or ""


def _branch(build: dict) -> str:
    return (build.get("build_trigger_metadata") or {}).get("branch") or ""


class CloudflareBuilds:
    def __init__(self, api: Cloudflare | None = None):
        self.api = api or Cloudflare()

    def preflight(self, path: Path, base_sha: str, config: PrLoopConfig) -> str | None:
        if checkout.read_at(path, base_sha, SCRIPT) is None:
            return f"{SCRIPT} is missing"
        try:
            found = self.api.settings(self.api.tag(config.worker))
        except CloudflareError as exc:
            return str(exc)
        production = found.get("production_settings") or {}
        previews = found.get("previews_base_config") or {}
        # Other branches, Minion's among them, are built with the preview settings.
        for command in (production.get("build_command"), previews.get("build_command")):
            if command != BUILD_COMMAND:
                return f"the Worker's build commands must both be '{BUILD_COMMAND}'"
        # Otherwise agent-written code is deployed and running before anyone has read it.
        # In the preview settings, `deploy_command` is the preview command.
        deploys = (previews.get("deploy_command") or "").strip() not in NO_PREVIEW
        if deploys and not config.allow_previews:
            return (
                "the Worker's preview command deploys every branch; set it to 'true', or accept"
                " that with verify.allow_previews"
            )
        return None

    def poll(
        self, path: Path, repo: str, sha: str, branch: str, config: PrLoopConfig
    ) -> VerifyResult:
        builds = [b for b in self.api.builds(self.api.tag(config.worker)) if _commit(b) == sha]
        found = [b for b in builds if _branch(b) == branch]
        if not found:
            # Pushing a commit that was already built may start nothing. An earlier success
            # for the very same commit will do; only the base commit can have one.
            found = [b for b in builds if b.get("build_outcome") in PASSED]
        if not found:
            return VerifyResult(state="pending")
        build = max(found, key=lambda b: b.get("created_on") or "")
        build_id = build["build_uuid"]
        base = {"run_id": build_id, "run_url": f"Cloudflare build {build_id} of {config.worker}"}
        outcome = build.get("build_outcome")
        if not outcome:
            return VerifyResult(state="pending", **base)
        if outcome in PASSED:
            checks = [Check(step=CHECK, status="PASS")]
            return VerifyResult(state="passed", checks=checks, **base)
        if outcome in FAILED:
            checks = [Check(step=CHECK, status="FAIL")]
            log = self.api.log(build_id)
            return VerifyResult(state="failed", checks=checks, log_tail=log, **base)
        # Cancelled, skipped or unknown: nothing says the code is at fault, so no auto-fix.
        return VerifyResult(state="infrastructure", log_tail=str(outcome), **base)

    def cancel(self, repo: str, branch: str) -> None:
        """Stops running builds of the branch. A branch belongs to one task."""
        for worker in allowed_workers():
            # Best effort: a failure here must not keep a task from being cleaned up.
            try:
                for build in self.api.builds(self.api.tag(worker)):
                    if _branch(build) == branch and not build.get("build_outcome"):
                        self.api.cancel(build["build_uuid"])
            except (RuntimeError, httpx.HTTPError) as exc:
                log.warning("could not cancel builds of %s: %s", worker, type(exc).__name__)
