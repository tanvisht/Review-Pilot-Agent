"""Semantic validation: is every finding actually postable against this diff?

This is deterministic and deliberately strict. A finding that survives here can
be posted as an inline GitHub review comment without a 422.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from review_pilot.diff.parser import FileDiff
from review_pilot.schemas.models import Finding, InvalidFinding


@dataclass
class ValidationReport:
    valid: list[Finding] = field(default_factory=list)
    invalid: list[InvalidFinding] = field(default_factory=list)

    def extend(self, other: "ValidationReport") -> None:
        self.valid.extend(other.valid)
        self.invalid.extend(other.invalid)


def check_finding(f: Finding, files: dict[str, FileDiff], known_refs: set[str] | None = None) -> list[str]:
    errors: list[str] = []
    fd = files.get(f.path)
    if fd is None:
        return [f"path '{f.path}' is not part of this diff"]
    if fd.status == "deleted":
        return [f"path '{f.path}' is deleted; comments must target the new file"]
    if fd.is_binary:
        return [f"path '{f.path}' is binary"]

    right = fd.right_lines
    start, end = f.span
    if start not in right:
        errors.append(f"line {start} is not an added or context line in {f.path}")
    if end != start:
        if end not in right:
            errors.append(f"end_line {end} is not an added or context line in {f.path}")
        else:
            h_start, h_end = fd.hunk_for(start), fd.hunk_for(end)
            if h_start is None or h_start is not h_end:
                errors.append("multi-line range must stay inside a single hunk")
            elif any(n not in h_start.right_lines for n in range(start, end + 1)):
                errors.append("multi-line range spans removed-only region")

    if f.suggestion is not None and not errors:
        if f.suggestion.strip() == "":
            errors.append("suggestion is empty; omit it instead")
        else:
            original = _right_text(fd, start, end)
            if original is not None and original == f.suggestion.rstrip("\n"):
                errors.append("suggestion is identical to the existing code")

    if known_refs is not None:
        unknown = [r for r in f.references if r not in known_refs]
        if unknown:
            errors.append(f"unknown context references: {unknown}")
    return errors


def _right_text(fd: FileDiff, start: int, end: int) -> str | None:
    by_line = {ln.new_lineno: ln.content for h in fd.hunks for ln in h.lines if ln.new_lineno is not None}
    try:
        return "\n".join(by_line[n] for n in range(start, end + 1))
    except KeyError:
        return None


def validate_findings(findings: list[Finding], files: list[FileDiff],
                      known_refs: set[str] | None = None) -> ValidationReport:
    index = {fd.path: fd for fd in files}
    report = ValidationReport()
    for f in findings:
        errs = check_finding(f, index, known_refs)
        if errs:
            report.invalid.append(InvalidFinding(raw=f.model_dump(mode="json"), errors=errs, stage="semantic"))
        else:
            report.valid.append(f)
    return report
