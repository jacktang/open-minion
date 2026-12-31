"""Runs steps in Docker on the worker: the inner loop, and the `local` provider.

This runs agent-written code on your machine. The container gets no network, no environment
variables, no Linux capabilities and only a copy of the commit's files.
"""

import os
import shutil
import subprocess
import tempfile
import time
import uuid
from collections.abc import Callable
from pathlib import Path

from ..schema import Check, InnerLoopConfig, PrLoopConfig, VerifyResult
from ..scm import checkout

STEP_SECONDS = 900
LOG_TAIL_CHARS = 20_000
MAX_OUTPUT_BYTES = 20_000_000
LABEL = "open-minion.branch"


def command(image: str, source: str, branch: str, name: str, script: str) -> list[str]:
    return [
        "docker",
        "run",
        "--rm",
        # The repository names the image, so only one the worker already has may run.
        "--pull",
        "never",
        "--name",
        name,
        "--label",
        f"{LABEL}={branch}",
        "--network",
        "none",
        "--cap-drop",
        "ALL",
        "--security-opt",
        "no-new-privileges",
        "--pids-limit",
        "512",
        "--memory",
        "2g",
        "--cpus",
        "2",
        "--user",
        f"{os.getuid() or 65534}:{os.getgid() or 65534}",
        "--env",
        "HOME=/tmp",
        "--tmpfs",
        "/tmp:exec",
        "--volume",
        f"{source}:/work",
        "--workdir",
        "/work",
        "--entrypoint",
        "sh",
        image,
        "-c",
        script,
    ]


def _docker(*args: str, timeout: float = 60) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["docker", *args], capture_output=True, text=True, errors="replace", timeout=timeout
    )


class LocalDocker:
    def __init__(
        self, inner: InnerLoopConfig | None = None, beat: Callable[[], None] = lambda: None
    ):
        self.inner = inner  # needed to run anything, not to cancel
        self.beat = beat  # called while a step runs, so that a cancel can reach it

    def problem(self) -> str | None:
        """Why the steps cannot run on this worker, or None."""
        if not shutil.which("docker"):
            return "docker is not installed on the worker"
        if _docker("info").returncode:
            return "the Docker daemon is not running"
        if self.inner and _docker("image", "inspect", self.inner.image).returncode:
            return f"the image {self.inner.image} is not on the worker; build or pull it there"
        return None

    def preflight(self, path: Path, base_sha: str, config: PrLoopConfig) -> str | None:
        assert self.inner
        if not config.required_steps:
            return "`--local` needs `required_steps`"
        if missing := [s for s in config.required_steps if s not in self.inner.steps]:
            return f"the inner loop's steps lack {', '.join(missing)}"
        return self.problem()

    def poll(
        self, path: Path, repo: str, sha: str, branch: str, config: PrLoopConfig
    ) -> VerifyResult:
        assert self.inner  # `preflight` checked it
        steps = {name: self.inner.steps[name] for name in config.required_steps}
        return self.run(path, sha, branch, steps)

    def run(self, path: Path, sha: str, branch: str, steps: dict[str, str]) -> VerifyResult:
        """Runs each step on the files of `sha`."""
        assert self.inner
        self.cancel("", branch)  # a worker that died may have left one running
        checks, logs = [], []
        for step, script in steps.items():
            # A fresh copy each time, so one step cannot change what the next one checks.
            with tempfile.TemporaryDirectory(prefix="minion-verify-") as work:
                source = Path(work) / "src"
                checkout.export(path, sha, source)
                _open_up(source)
                code, output = self._step(self.inner.image, source, branch, script)
            if code == 125:  # Docker itself failed, for example a missing image
                return VerifyResult(state="infrastructure", log_tail=output[-2000:])
            checks.append(Check(step=step, status="PASS" if code == 0 else "FAIL"))
            if code:
                logs.append(f"$ {script}  (step {step}, exit {code})\n{output}")
        state = "failed" if logs else "passed"
        return VerifyResult(
            state=state,
            checks=checks,
            run_url=f"local Docker, image {self.inner.image}",
            log_tail="\n".join(logs)[-LOG_TAIL_CHARS:],
        )

    def _step(self, image: str, source: Path, branch: str, script: str) -> tuple[int, str]:
        name = f"minion-{uuid.uuid4().hex[:12]}"
        args = command(image, str(source), branch, name, script)
        with tempfile.TemporaryFile() as log:
            process = subprocess.Popen(args, stdout=log, stderr=subprocess.STDOUT)
            started, problem = time.monotonic(), ""
            try:
                while process.poll() is None:
                    self.beat()
                    if time.monotonic() - started > STEP_SECONDS:
                        problem = f"timed out after {STEP_SECONDS} seconds"
                        break
                    if os.fstat(log.fileno()).st_size > MAX_OUTPUT_BYTES:
                        problem = "stopped: too much output"
                        break
                    time.sleep(0.2)
            finally:
                if process.poll() is None:
                    _docker("rm", "-f", name)
                    process.kill()
                    process.wait()
            size = log.seek(0, os.SEEK_END)
            log.seek(max(0, size - LOG_TAIL_CHARS))
            output = log.read().decode(errors="replace")
        if problem:
            return 1, f"{output}\n{problem}"
        return process.returncode, output

    def cancel(self, repo: str, branch: str) -> None:
        if not shutil.which("docker"):
            return
        found = _docker("ps", "-q", "--filter", f"label={LABEL}={branch}").stdout.split()
        if found:
            _docker("rm", "-f", *found)


def _open_up(source: Path) -> None:
    """The container's user may differ from the worker's, so let it write the copy."""
    if os.getuid():
        return
    for item in [source, *source.rglob("*")]:
        if not item.is_symlink():
            item.chmod(item.stat().st_mode | (0o777 if item.is_dir() else 0o666))
    source.parent.chmod(0o755)
