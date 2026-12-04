"""Source-control port. The graph only ever talks to this interface."""

from __future__ import annotations

import re
from typing import Protocol

from review_pilot.schemas.models import PullRequest, PullRequestRef, ReviewComment

PR_URL = re.compile(r"^https?://github\.com/([\w.-]+)/([\w.-]+)/pull/(\d+)(?:[/?#].*)?$")
PR_SHORT = re.compile(r"^([\w.-]+)/([\w.-]+)#(\d+)$")


def parse_pr_ref(value: str) -> PullRequestRef:
    value = value.strip()
    m = PR_URL.match(value) or PR_SHORT.match(value)
    if not m:
        raise ValueError(f"not a GitHub pull request reference: {value!r} "
                         "(expected https://github.com/owner/repo/pull/N or owner/repo#N)")
    return PullRequestRef(owner=m.group(1), repo=m.group(2), number=int(m.group(3)))


class ScmClient(Protocol):
    def get_pull_request(self, ref: PullRequestRef) -> PullRequest: ...
    def get_diff(self, ref: PullRequestRef) -> str: ...
    def get_file(self, ref: PullRequestRef, path: str, sha: str) -> str | None: ...
    def create_review(self, ref: PullRequestRef, head_sha: str, body: str, event: str,
                      comments: list[ReviewComment]) -> str: ...


class StaticScm:
    """In-memory SCM: used for raw-diff reviews (no GitHub), tests and the eval harness."""

    def __init__(self, diff: str, pr: PullRequest | None = None, files: dict[str, str] | None = None):
        self.diff = diff
        self.pr = pr or PullRequest(ref=PullRequestRef(owner="local", repo="diff", number=1),
                                    title="Local diff", head_sha="local")
        self.files = files or {}
        self.posted: list[dict] = []

    def get_pull_request(self, ref):
        return self.pr

    def get_diff(self, ref):
        return self.diff

    def get_file(self, ref, path, sha):
        return self.files.get(path)

    def create_review(self, ref, head_sha, body, event, comments):
        self.posted.append({"head_sha": head_sha, "body": body, "event": event,
                            "comments": [c.model_dump() for c in comments]})
        return f"static-review-{len(self.posted)}"
