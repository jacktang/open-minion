"""GitHub REST and Actions, backed by a local bare repository. "unit" really runs pytest."""

import json
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse


class FakeGitHub:
    def __init__(self, bare, title="Add is wrong"):
        self.bare, self.title = bare, title
        self.runs: dict[str, dict] = {}
        self.pulls: list[dict] = []
        self.reviews: list[dict] = []
        self.comments: list[dict] = []  # inline review comments
        self.notes: list[dict] = []  # ordinary PR comments
        self.replies: list[tuple[str, str]] = []
        self.writers = {"owner"}
        self.verdicts: list[dict] = []  # people's reviews of the pull request
        self.pull_state: dict = {}  # "state", "merged_at", "merged_by"
        self.closed_by = None
        self.lock = threading.Lock()
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _send(self, data, status=200):
                raw = data.encode() if isinstance(data, str) else json.dumps(data).encode()
                self.send_response(status)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self):
                url = urlparse(self.path)
                self._send(*fake.get(url.path, parse_qs(url.query)))

            def do_POST(self):
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                if self.path.endswith("/pulls"):
                    data = json.loads(body)
                    data["html_url"] = f"https://example.test/pull/{len(fake.pulls) + 1}"
                    fake.pulls.append(data)
                    return self._send(data, 201)
                if "/issues/" in self.path and self.path.endswith("/comments"):
                    fake.notes.append(json.loads(body))
                if self.path.endswith("/replies") or self.path.endswith("/comments"):
                    fake.replies.append((self.path, json.loads(body)["body"]))
                    return self._send({}, 201)
                if self.path.endswith("/reviews"):
                    fake.reviews.append(json.loads(body))
                    return self._send({}, 200)
                self._send({}, 202)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def git(self, *args, cwd=None):
        done = subprocess.run(
            ["git", *args], cwd=cwd or self.bare, capture_output=True, text=True, check=True
        )
        return done.stdout.strip()

    def run_for(self, sha, branch):
        with self.lock:
            if sha not in self.runs:
                with tempfile.TemporaryDirectory() as work:
                    self.git("clone", "-q", str(self.bare), work)
                    self.git("checkout", "-q", sha, cwd=work)
                    done = subprocess.run(
                        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"],
                        cwd=work,
                        capture_output=True,
                        text=True,
                    )
                number = len(self.runs) + 1
                self.runs[sha] = {
                    "id": number,
                    "head_sha": sha,
                    "head_branch": branch,
                    "status": "completed",
                    "conclusion": "success" if done.returncode == 0 else "failure",
                    "html_url": f"https://example.test/runs/{number}",
                    "log": done.stdout,
                }
            return self.runs[sha]

    def get(self, path, query):
        parts = path.removeprefix("/repos/o/r").strip("/").split("/")
        if path == "/repos/o/r":
            return ({"default_branch": "main"},)
        if parts == ["issues", "1"]:
            issue = {"title": self.title, "body": "add(2, 3) should be 5"}
            return (issue | {"closed_by": self.closed_by},)
        if parts[:3] == ["git", "ref", "heads"]:
            return ({"object": {"sha": self.git("rev-parse", "main")}},)
        if parts[:2] == ["actions", "workflows"]:
            run = self.run_for(query["head_sha"][0], query["branch"][0])
            return ({"workflow_runs": [run]},)
        if parts == ["actions", "runs"]:
            return ({"workflow_runs": []},)
        if parts[:2] == ["actions", "runs"] and parts[-1] == "jobs":
            run = next(r for r in self.runs.values() if r["id"] == int(parts[2]))
            steps = [{"name": n, "conclusion": "success"} for n in ("format", "lint")]
            steps.append({"name": "unit", "conclusion": run["conclusion"]})
            job = {"id": run["id"], "conclusion": run["conclusion"], "steps": steps}
            return ({"jobs": [job]},)
        if parts[:2] == ["actions", "jobs"]:
            return (next(r for r in self.runs.values() if r["id"] == int(parts[2]))["log"],)
        if parts[:1] == ["pulls"] and parts[-1] == "reviews":
            return (self.reviews + self.verdicts,)
        if parts[:1] == ["pulls"] and parts[-1] == "files":
            made = self.pulls[int(parts[1]) - 1]
            out = self.git("diff", "--numstat", f"{made['base']}...{made['head']}")
            rows = [line.split("\t") for line in out.splitlines()]
            return (
                [{"filename": n, "additions": int(a), "deletions": int(d)} for a, d, n in rows],
            )
        if parts[:1] == ["pulls"] and parts[-1] == "comments":
            return (self.comments,)
        if parts[:1] == ["issues"] and parts[-1] == "comments":
            return (self.notes,)
        if parts[:1] == ["collaborators"]:
            return ({"permission": "write" if parts[1] in self.writers else "read"},)
        if parts[:1] == ["pulls"] and len(parts) == 2:
            made = self.pulls[int(parts[1]) - 1]
            head = {"ref": made["head"], "sha": self.git("rev-parse", made["head"])}
            head["repo"] = {"full_name": "o/r"}
            found = {"state": "open", "head": head, "base": {"ref": made["base"]}}
            return (found | self.pull_state,)
        if parts == ["pulls"]:
            return (self.pulls,)
        return ({"message": "not found"}, 404)
