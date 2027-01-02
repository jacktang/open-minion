"""The few GitHub REST calls the worker needs."""

import base64
import os
import time
from pathlib import Path
from urllib.parse import quote

import httpx
import jwt


class GitHub:
    """Uses `GITHUB_TOKEN` if set, otherwise a GitHub App installation token."""

    def __init__(self, api: str):
        self.api = api.rstrip("/")

    def token(self, repo: str) -> str | None:
        if token := os.environ.get("MINION_GITHUB_TOKEN") or os.environ.get("GITHUB_TOKEN"):
            return token
        app_id = os.environ.get("MINION_GITHUB_APP_ID")
        key_path = os.environ.get("MINION_GITHUB_APP_KEY")
        if not (app_id and key_path):
            return None
        now = int(time.time())
        app_jwt = jwt.encode(
            {"iat": now - 60, "exp": now + 540, "iss": app_id},
            Path(key_path).read_text(),
            algorithm="RS256",
        )
        headers = {"Authorization": f"Bearer {app_jwt}"}
        with httpx.Client(base_url=self.api, headers=headers, timeout=30) as http:
            found = http.get(f"/repos/{repo}/installation")
            found.raise_for_status()
            made = http.post(f"/app/installations/{found.json()['id']}/access_tokens")
            made.raise_for_status()
            return made.json()["token"]

    def _client(self, repo: str) -> httpx.Client:
        headers = {"Accept": "application/vnd.github+json"}
        if token := self.token(repo):
            headers["Authorization"] = f"Bearer {token}"
        return httpx.Client(
            base_url=f"{self.api}/repos/{repo}",
            headers=headers,
            timeout=30,
            follow_redirects=True,  # job logs redirect; httpx drops the token across hosts
        )

    def _request(self, repo: str, method: str, path: str, **kwargs) -> httpx.Response:
        with self._client(repo) as http:
            response = http.request(method, path, **kwargs)
        response.raise_for_status()
        return response

    def issue(self, repo: str, number: int) -> dict:
        return self._request(repo, "GET", f"/issues/{number}").json()

    def default_branch(self, repo: str) -> str:
        # Not through `_client`: an empty path there gains a slash, which GitHub rejects.
        headers = {"Accept": "application/vnd.github+json"}
        if token := self.token(repo):
            headers["Authorization"] = f"Bearer {token}"
        response = httpx.get(f"{self.api}/repos/{repo}", headers=headers, timeout=30)
        response.raise_for_status()
        return response.json()["default_branch"]

    def branch_sha(self, repo: str, branch: str) -> str:
        return self._request(repo, "GET", f"/git/ref/heads/{branch}").json()["object"]["sha"]

    def runs(self, repo: str, workflow: str, sha: str, branch: str) -> list[dict]:
        params = {"head_sha": sha, "branch": branch, "event": "push", "per_page": 20}
        path = f"/actions/workflows/{workflow}/runs"
        return self._request(repo, "GET", path, params=params).json()["workflow_runs"]

    def jobs(self, repo: str, run_id: int) -> list[dict]:
        path = f"/actions/runs/{run_id}/jobs"
        return self._request(repo, "GET", path, params={"per_page": 100}).json()["jobs"]

    def job_log(self, repo: str, job_id: int) -> str:
        return self._request(repo, "GET", f"/actions/jobs/{job_id}/logs").text

    def cancel_runs(self, repo: str, branch: str) -> None:
        params = {"branch": branch, "per_page": 50}
        runs = self._request(repo, "GET", "/actions/runs", params=params).json()
        for run in runs["workflow_runs"]:
            if run["status"] != "completed":
                try:
                    self._request(repo, "POST", f"/actions/runs/{run['id']}/cancel")
                except httpx.HTTPStatusError as exc:
                    if exc.response.status_code != 409:  # it finished meanwhile
                        raise

    def find_pr(self, repo: str, branch: str) -> dict | None:
        owner = repo.split("/")[0]
        params = {"head": f"{owner}:{branch}", "state": "all"}
        found = self._request(repo, "GET", "/pulls", params=params).json()
        return found[0] if found else None

    def open_draft_pr(self, repo: str, branch: str, base: str, title: str, body: str) -> str:
        if existing := self.find_pr(repo, branch):
            return existing["html_url"]
        data = {"title": title, "head": branch, "base": base, "body": body, "draft": True}
        return self._request(repo, "POST", "/pulls", json=data).json()["html_url"]

    def post_review(
        self, repo: str, number: int, sha: str, marker: str, body: str, comments: list[dict]
    ) -> None:
        """One review of type COMMENT. Safe to retry: `marker` identifies it."""
        path = f"/pulls/{number}/reviews"
        if any(marker in (r.get("body") or "") for r in self.pages(repo, path)):
            return
        data = {"commit_id": sha, "event": "COMMENT", "body": f"{body}\n{marker}"}
        try:
            self._request(repo, "POST", path, json=data | {"comments": comments})
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code != 422 or not comments:
                raise
            # A line GitHub will not accept: keep the text rather than lose the review.
            listed = [f"- `{c['path']}:{c['line']}` {c['body']}" for c in comments]
            data["body"] = "\n\n".join([body, *listed, marker])
            self._request(repo, "POST", path, json=data)

    def can_write(self, repo: str, user: str) -> bool:
        try:
            found = self._request(repo, "GET", f"/collaborators/{user}/permission").json()
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 404:
                return False
            raise
        return found.get("permission") in ("admin", "write")

    def post(self, repo: str, path: str, data: dict) -> None:
        self._request(repo, "POST", path, json=data)

    def file(self, repo: str, path: str, ref: str) -> str | None:
        try:
            found = self._request(repo, "GET", f"/contents/{path}", params={"ref": ref}).json()
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 404:
                return None
            raise
        return base64.b64decode(found["content"]).decode(errors="replace")

    def commits(self, repo: str, sha: str) -> list[dict]:
        """The newest 100 commits reachable from `sha`."""
        params = {"sha": sha, "per_page": 100}
        return self._request(repo, "GET", "/commits", params=params).json()

    def commit_pulls(self, repo: str, sha: str) -> list[dict]:
        return self._request(repo, "GET", f"/commits/{sha}/pulls").json()

    def sha_runs(self, repo: str, workflow: str, sha: str) -> list[dict]:
        """Runs of a commit on any branch and event."""
        params = {"head_sha": sha, "per_page": 30}
        path = f"/actions/workflows/{workflow}/runs"
        return self._request(repo, "GET", path, params=params).json()["workflow_runs"]

    def rerun_failed(self, repo: str, run_id: int) -> None:
        self._request(repo, "POST", f"/actions/runs/{run_id}/rerun-failed-jobs")

    def create_branch(self, repo: str, branch: str, sha: str) -> None:
        """Safe to retry: a branch already at `sha` is fine."""
        data = {"ref": f"refs/heads/{branch}", "sha": sha}
        try:
            self._request(repo, "POST", "/git/refs", json=data)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code != 422 or self.branch_sha(repo, branch) != sha:
                raise

    def delete_branch(self, repo: str, branch: str) -> None:
        if not branch.startswith(("minion/", "minion-staging/")):
            raise ValueError(f"refusing to delete outside minion/: {branch}")
        try:
            self._request(repo, "DELETE", f"/git/refs/heads/{branch}")
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code not in (404, 422):  # already gone
                raise

    def move_branch(self, repo: str, branch: str, sha: str) -> None:
        """Fast-forwards `branch` to `sha`, creating it if it is missing."""
        try:
            data = {"sha": sha, "force": False}
            self._request(repo, "PATCH", f"/git/refs/heads/{branch}", json=data)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code not in (404, 422):
                raise
            if "does not exist" not in exc.response.text and exc.response.status_code != 404:
                raise
            self.create_branch(repo, branch, sha)

    def comment(self, repo: str, number: int, marker: str, body: str) -> None:
        """One PR comment per marker. Safe to retry."""
        path = f"/issues/{number}/comments"
        if not any(marker in (c.get("body") or "") for c in self.pages(repo, path)):
            self.post(repo, path, {"body": f"{body}\n\n{marker}"})

    def pages(self, repo: str, path: str) -> list[dict]:
        found: list[dict] = []
        for page in range(1, 11):
            url = f"{path}{'&' if '?' in path else '?'}per_page=100&page={page}"
            batch = self._request(repo, "GET", url).json()
            found += batch
            if len(batch) < 100:
                break
        return found

    def pull(self, repo: str, number: int) -> dict:
        return self._request(repo, "GET", f"/pulls/{number}").json()

    def labelled(self, repo: str, label: str) -> list[int]:
        """The open pull requests with `label`."""
        path = f"/issues?state=open&labels={quote(label)}"
        return sorted(x["number"] for x in self.pages(repo, path) if x.get("pull_request"))

    def labelled_at(self, repo: str, number: int, label: str) -> str | None:
        events = self.pages(repo, f"/issues/{number}/events")
        times = [
            e["created_at"]
            for e in events
            if e["event"] == "labeled" and (e.get("label") or {}).get("name") == label
        ]
        return max(times, default=None)

    def add_label(self, repo: str, number: int, label: str) -> None:
        self.post(repo, f"/issues/{number}/labels", {"labels": [label]})

    def remove_label(self, repo: str, number: int, label: str) -> None:
        try:
            self._request(repo, "DELETE", f"/issues/{number}/labels/{quote(label)}")
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code != 404:
                raise

    def ensure_label(self, repo: str, label: str, color: str) -> None:
        try:
            self.post(repo, "/labels", {"name": label, "color": color})
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code != 422:  # it exists
                raise

    def merge_into(self, repo: str, branch: str, sha: str, message: str) -> str:
        """Merges `sha` into `branch`. The new head of `branch`."""
        data = {"base": branch, "head": sha, "commit_message": message}
        made = self._request(repo, "POST", "/merges", json=data)
        return made.json()["sha"] if made.status_code == 201 else self.branch_sha(repo, branch)

    def merge_pull(self, repo: str, number: int, sha: str) -> str:
        """Merges a pull request, only if its head is still `sha`. The merge commit."""
        data = {"sha": sha, "merge_method": "merge"}
        return self._request(repo, "PUT", f"/pulls/{number}/merge", json=data).json()["sha"]

    def merge_commits_allowed(self, repo: str) -> bool:
        # An empty path through `_client` gains a slash, which GitHub rejects.
        headers = {"Accept": "application/vnd.github+json"}
        if token := self.token(repo):
            headers["Authorization"] = f"Bearer {token}"
        response = httpx.get(f"{self.api}/repos/{repo}", headers=headers, timeout=30)
        response.raise_for_status()
        return response.json().get("allow_merge_commit", True)

    def tree(self, repo: str, sha: str) -> str:
        return self._request(repo, "GET", f"/git/commits/{sha}").json()["tree"]["sha"]
