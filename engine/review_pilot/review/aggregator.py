"""Merge, de-duplicate, rank and budget findings from all specialists."""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass

from review_pilot.schemas.models import Finding, ReviewComment, Severity

_WORD = re.compile(r"[a-z0-9_]+")
SEVERITY_ORDER = [Severity.blocker, Severity.major, Severity.minor, Severity.nit]


def _tokens(text: str) -> set[str]:
    return set(_WORD.findall(text.lower()))


def similar(a: Finding, b: Finding, line_window: int = 2, jaccard: float = 0.5) -> bool:
    if a.path != b.path:
        return False
    a0, a1 = a.span
    b0, b1 = b.span
    if a0 - line_window > b1 or b0 - line_window > a1:
        return False
    ta, tb = _tokens(a.title), _tokens(b.title)
    if not ta or not tb:
        return False
    return len(ta & tb) / len(ta | tb) >= jaccard


def dedupe(findings: list[Finding]) -> list[Finding]:
    """Greedy dedupe: highest-scoring finding in a cluster wins."""
    kept: list[Finding] = []
    for f in sorted(findings, key=lambda x: (-x.score, x.path, x.line)):
        if not any(similar(f, k) for k in kept):
            kept.append(f)
    return kept


@dataclass
class AggregateResult:
    findings: list[Finding]
    over_budget: int
    below_floor: int
    duplicates: int


def aggregate(findings: list[Finding], max_comments: int = 15,
              severity_floor: Severity = Severity.nit) -> AggregateResult:
    floor_idx = SEVERITY_ORDER.index(severity_floor)
    allowed = [f for f in findings if SEVERITY_ORDER.index(f.severity) <= floor_idx]
    below = len(findings) - len(allowed)
    unique = dedupe(allowed)
    dupes = len(allowed) - len(unique)
    ranked = sorted(unique, key=lambda x: (SEVERITY_ORDER.index(x.severity), -x.score, x.path, x.line))
    # Blockers are never dropped by the budget.
    blockers = [f for f in ranked if f.severity is Severity.blocker]
    rest = [f for f in ranked if f.severity is not Severity.blocker]
    budget = max(0, max_comments - len(blockers))
    final = blockers + rest[:budget]
    return AggregateResult(final, len(rest) - len(rest[:budget]), below, dupes)


def verdict(findings: list[Finding]) -> str:
    return "REQUEST_CHANGES" if any(f.severity is Severity.blocker for f in findings) else "COMMENT"


def summarize(findings: list[Finding], files_reviewed: int, partial: bool, dropped: int) -> str:
    if not findings:
        head = f"No issues found across {files_reviewed} file(s)."
    else:
        sev = Counter(f.severity.value for f in findings)
        parts = [f"{sev[s.value]} {s.value}" for s in SEVERITY_ORDER if sev[s.value]]
        head = f"Found {len(findings)} issue(s) across {files_reviewed} file(s): " + ", ".join(parts) + "."
    notes = []
    if partial:
        notes.append("This PR exceeded the size budget; only the highest-churn files were reviewed.")
    if dropped:
        notes.append(f"{dropped} candidate finding(s) were discarded by validation.")
    return " ".join([head, *notes])


def to_comment(f: Finding) -> ReviewComment:
    body = f"**{f.severity.value.upper()} · {f.title}**\n\n{f.rationale}"
    if f.suggestion:
        body += f"\n\n```suggestion\n{f.suggestion.rstrip()}\n```"
    body += f"\n\n<sub>Review Pilot · {f.agent} · confidence {f.confidence:.2f}</sub>"
    start, end = f.span
    return ReviewComment(path=f.path, line=end, start_line=start if end != start else None, body=body)
