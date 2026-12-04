"""Direct GitHub REST adapter.

Used when the MCP server is not available (e.g. pure-Python installs). The
production path is ``McpGithubScm``; both satisfy ``ScmClient``.
"""

from __future__ import annotations

import base64
import random
import time

import httpx

from review_pilot.schemas.models import PullRequest, PullRequestRef, ReviewComment

API = "https://api.github.com"


class GitHubError(RuntimeError):
    pass


class GithubRestScm:
    def __init__(self, token: str | None, client: httpx.Client | None = None, max_retries: int = 3):
        headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28",
                   "User-Agent": "review-pilot"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        self.http = client or httpx.Client(base_url=API, headers=headers, timeout=30)
        self.max_retries = max_retries

    def _req(self, method: str, url: str, **kw) -> httpx.Response:
        for attempt in range(self.max_retries + 1):
            r = self.http.request(method, url, **kw)
            if r.status_code in (403, 429) and r.headers.get("x-ratelimit-remaining") == "0":
                reset = int(r.headers.get("x-ratelimit-reset", "0"))
                wait = max(1, min(60, reset - int(time.time())))
                if attempt < self.max_retries:
                    time.sleep(wait)
                    continue
            if r.status_code >= 500 and attempt < self.max_retries:
                time.sleep(min(8, 0.5 * 2 ** attempt) + random.random() * 0.25)
                continue
            if r.status_code >= 400:
                raise GitHubError(f"{method} {url} -> {r.status_code}: {r.text[:300]}")
            return r
        raise GitHubError(f"{method} {url}: retries exhausted")

    def get_pull_request(self, ref: PullRequestRef) -> PullRequest:
        d = self._req("GET", f"/repos/{ref.owner}/{ref.repo}/pulls/{ref.number}").json()
        return PullRequest(ref=ref, title=d.get("title") or "", body=d.get("body") or "",
                           author=(d.get("user") or {}).get("login", ""),
                           base_sha=d["base"]["sha"], head_sha=d["head"]["sha"])

    def get_diff(self, ref: PullRequestRef) -> str:
        return self._req("GET", f"/repos/{ref.owner}/{ref.repo}/pulls/{ref.number}",
                         headers={"Accept": "application/vnd.github.diff"}).text

    def get_file(self, ref: PullRequestRef, path: str, sha: str) -> str | None:
        try:
            d = self._req("GET", f"/repos/{ref.owner}/{ref.repo}/contents/{path}", params={"ref": sha}).json()
        except GitHubError:
            return None
        if isinstance(d, dict) and d.get("encoding") == "base64":
            return base64.b64decode(d["content"]).decode("utf-8", errors="replace")
        return None

    def create_review(self, ref: PullRequestRef, head_sha: str, body: str, event: str,
                      comments: list[ReviewComment]) -> str:
        payload = {"commit_id": head_sha, "body": body, "event": event,
                   "comments": [_comment_payload(c) for c in comments]}
        d = self._req("POST", f"/repos/{ref.owner}/{ref.repo}/pulls/{ref.number}/reviews", json=payload).json()
        return str(d.get("html_url") or d.get("id"))


def _comment_payload(c: ReviewComment) -> dict:
    p = {"path": c.path, "line": c.line, "side": "RIGHT", "body": c.body}
    if c.start_line is not None:
        p.update(start_line=c.start_line, start_side="RIGHT")
    return p
