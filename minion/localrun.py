"""The `local` provider: the required steps run in Docker on the worker.

This runs agent-written code on your machine. The container gets no network, no environment
variables, no Linux capabilities and only a copy of the commit's files.
"""

import os
import shutil
import subprocess
import tempfile
import uuid
from pathlib import Path

from . import checkout
from .models import Check, VerifyConfig, VerifyResult

STEP_SECONDS = 900
LOG_TAIL_CHARS = 20_000
LABEL = "open-minion.branch"


def command(image: str, source: str, branch: str, name: str, script: str) -> list[str]:
    return [
        "docker",
        "run",
        "--rm",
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
    def preflight(self, path: Path, base_sha: str, config: VerifyConfig) -> str | None:
        if not config.local:
            return "verify.local is not set in .minion/config.yaml"
        if missing := [s for s in config.required_steps if s not in config.local.steps]:
            return f"verify.local.steps lacks {', '.join(missing)}"
        if not shutil.which("docker"):
            return "docker is not installed on the worker"
        if _docker("info").returncode:
            return "the Docker daemon is not running"
        return None

    def poll(
        self, path: Path, repo: str, sha: str, branch: str, config: VerifyConfig
    ) -> VerifyResult:
        assert config.local  # `preflight` checked it
        checks, logs = [], []
        with tempfile.TemporaryDirectory(prefix="minion-verify-") as work:
            source = Path(work) / "src"
            checkout.export(path, sha, source)
            _open_up(source)
            for step in config.required_steps:
                name = f"minion-{uuid.uuid4().hex[:12]}"
                script = config.local.steps[step]
                args = command(config.local.image, str(source), branch, name, script)
                try:
                    done = subprocess.run(
                        args,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.STDOUT,
                        text=True,
                        errors="replace",
                        timeout=STEP_SECONDS,
                    )
                    code, output = done.returncode, done.stdout
                except subprocess.TimeoutExpired:
                    _docker("rm", "-f", name)
                    code, output = 1, f"timed out after {STEP_SECONDS} seconds"
                if code == 125:  # Docker itself failed, for example a missing image
                    return VerifyResult(state="infrastructure", log_tail=output[-2000:])
                checks.append(Check(step=step, status="PASS" if code == 0 else "FAIL"))
                if code:
                    logs.append(f"$ {script}  (step {step}, exit {code})\n{output}")
        state = "failed" if logs else "passed"
        return VerifyResult(
            state=state,
            checks=checks,
            run_url=f"local Docker, image {config.local.image}",
            log_tail="\n".join(logs)[-LOG_TAIL_CHARS:],
        )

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
