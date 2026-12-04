"""Graph state. Only serialisable values live here so checkpoints can be persisted;
parsed diffs are re-derived from ``diff_text`` (cached) when a node needs them."""

from __future__ import annotations

import hashlib
from functools import lru_cache
from typing import TypedDict

from review_pilot.diff.parser import FileDiff, parse_unified_diff
from review_pilot.schemas.models import (
    ContextChunk,
    Finding,
    InvalidFinding,
    PullRequest,
    PullRequestRef,
    ReviewPlan,
    ReviewResult,
)


class ReviewState(TypedDict, total=False):
    pr_ref: PullRequestRef
    dry_run: bool
    pr: PullRequest
    diff_text: str
    reviewable: list[str]
    ignored: list[str]
    partial: bool
    skip_reason: str | None
    plan: ReviewPlan
    context: list[ContextChunk]
    pending_raw: list[dict]
    crew_errors: dict[str, str]
    crew_backend: str
    candidates_total: int
    valid: list[Finding]
    invalid: list[InvalidFinding]
    invalid_before_repair: int
    recovered_by_repair: int
    repair_attempts: int
    final: list[Finding]
    result: ReviewResult
    approved: bool


@lru_cache(maxsize=32)
def _parse_cached(digest: str, text: str) -> tuple[FileDiff, ...]:
    return tuple(parse_unified_diff(text))


def files_of(state: ReviewState, only_reviewable: bool = True) -> list[FileDiff]:
    text = state.get("diff_text", "")
    files = list(_parse_cached(hashlib.sha1(text.encode()).hexdigest(), text))
    if only_reviewable and "reviewable" in state:
        keep = set(state["reviewable"])
        files = [f for f in files if f.path in keep]
    return files
