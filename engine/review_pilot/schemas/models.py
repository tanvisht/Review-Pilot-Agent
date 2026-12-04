"""Typed contracts shared by every stage of the review.

Structural validation lives here (types, enums, bounds). Semantic validation
(does this line exist in the diff?) lives in ``review_pilot.review.validator``.
"""

from __future__ import annotations

from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

AgentName = Literal["correctness", "security", "performance", "tests", "maintainability"]
ALL_AGENTS: tuple[AgentName, ...] = ("correctness", "security", "performance", "tests", "maintainability")


class Severity(str, Enum):
    blocker = "blocker"
    major = "major"
    minor = "minor"
    nit = "nit"

    @property
    def weight(self) -> float:
        return {"blocker": 1.0, "major": 0.7, "minor": 0.4, "nit": 0.15}[self.value]


class Finding(BaseModel):
    """A single review comment anchored to the RIGHT side of the diff."""

    model_config = ConfigDict(extra="forbid")

    agent: AgentName
    path: str = Field(min_length=1)
    line: int = Field(ge=1, description="Line number in the new version of the file")
    end_line: int | None = Field(default=None, ge=1)
    severity: Severity
    confidence: float = Field(ge=0.0, le=1.0)
    title: str = Field(min_length=3, max_length=120)
    rationale: str = Field(min_length=20)
    suggestion: str | None = Field(default=None, description="Replacement text for line..end_line")
    references: list[str] = Field(default_factory=list, description="Context chunk ids used")

    @model_validator(mode="after")
    def _check_range(self) -> "Finding":
        if self.end_line is not None and self.end_line < self.line:
            raise ValueError("end_line must be >= line")
        return self

    @property
    def score(self) -> float:
        return round(self.severity.weight * self.confidence, 4)

    @property
    def span(self) -> tuple[int, int]:
        return (self.line, self.end_line or self.line)


class FindingList(BaseModel):
    """Wrapper used as a structured-output type for LLM agents."""

    findings: list[Finding] = Field(default_factory=list)


class InvalidFinding(BaseModel):
    raw: dict
    errors: list[str]
    stage: Literal["structural", "semantic"]


def coerce_findings(raw: list[dict]) -> tuple[list[Finding], list[InvalidFinding]]:
    """Structurally validate raw dicts produced by an agent."""
    ok: list[Finding] = []
    bad: list[InvalidFinding] = []
    for item in raw:
        if isinstance(item, Finding):
            ok.append(item)
            continue
        try:
            ok.append(Finding.model_validate(item))
        except ValidationError as exc:
            errs = [f"{'.'.join(str(p) for p in e['loc']) or '<root>'}: {e['msg']}" for e in exc.errors()]
            bad.append(InvalidFinding(raw=item if isinstance(item, dict) else {"value": repr(item)},
                                      errors=errs, stage="structural"))
    return ok, bad


class PullRequestRef(BaseModel):
    owner: str
    repo: str
    number: int = Field(ge=1)

    @property
    def slug(self) -> str:
        return f"{self.owner}/{self.repo}#{self.number}"


class PullRequest(BaseModel):
    ref: PullRequestRef
    title: str = ""
    body: str = ""
    author: str = ""
    base_sha: str = ""
    head_sha: str = ""


class ReviewPlan(BaseModel):
    agents: list[AgentName]
    focus: dict[str, list[str]] = Field(default_factory=dict, description="path -> focus hints")
    rationale: str = ""


class ContextChunk(BaseModel):
    id: str
    path: str
    start_line: int
    end_line: int
    text: str
    score: float = 0.0


class ReviewComment(BaseModel):
    path: str
    line: int
    start_line: int | None = None
    body: str


class ReviewResult(BaseModel):
    pr: PullRequest
    status: Literal["posted", "dry_run", "skipped", "awaiting_human", "rejected", "stale"]
    verdict: Literal["COMMENT", "REQUEST_CHANGES"] = "COMMENT"
    summary: str = ""
    findings: list[Finding] = Field(default_factory=list)
    dropped: list[InvalidFinding] = Field(default_factory=list)
    skipped_reason: str | None = None
    partial: bool = False
    metrics: dict[str, float | int] = Field(default_factory=dict)

    def to_markdown(self) -> str:
        lines = [f"## Review Pilot — {self.pr.ref.slug}", "", self.summary, ""]
        for f in self.findings:
            lines.append(f"- **[{f.severity.value}]** `{f.path}:{f.line}` {f.title} _({f.agent}, "
                         f"conf {f.confidence:.2f})_")
            lines.append(f"  {f.rationale}")
        return "\n".join(lines).strip() + "\n"
