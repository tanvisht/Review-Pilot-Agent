"""Deterministic triage: what is worth reviewing, and which specialists should run."""

from __future__ import annotations

import fnmatch
from dataclasses import dataclass, field

from review_pilot.diff.parser import FileDiff
from review_pilot.schemas.models import ALL_AGENTS, AgentName, ReviewPlan

DEFAULT_IGNORES = [
    "*.lock", "package-lock.json", "pnpm-lock.yaml", "yarn.lock", "poetry.lock", "Cargo.lock", "go.sum",
    "*.min.js", "*.min.css", "*.map", "*.snap",
    "vendor/*", "*/vendor/*", "node_modules/*", "*/node_modules/*", "dist/*", "build/*",
    "*_pb2.py", "*.pb.go", "*.generated.*", "*/generated/*",
    "*.png", "*.jpg", "*.jpeg", "*.gif", "*.svg", "*.ico", "*.pdf", "*.woff", "*.woff2",
]
DOC_PATTERNS = ["*.md", "*.rst", "*.txt", "docs/*", "*/docs/*", "LICENSE*", "CHANGELOG*"]
TEST_PATTERNS = ["test_*.py", "*_test.py", "*/tests/*", "tests/*", "*.test.ts", "*.test.tsx", "*.test.js",
                 "*.spec.ts", "*.spec.js", "*Test.java", "*/__tests__/*", "*/src/test/*"]
CODE_EXT = {".py", ".ts", ".tsx", ".js", ".jsx", ".java", ".go", ".rb", ".rs", ".kt", ".cs", ".php", ".sql"}
SQL_OR_IO_HINTS = ("select ", "insert ", "update ", "execute(", "query(", "fetch(", "requests.", "http")


def _match(path: str, patterns: list[str]) -> bool:
    name = path.rsplit("/", 1)[-1]
    return any(fnmatch.fnmatch(path, p) or fnmatch.fnmatch(name, p) for p in patterns)


def is_test(path: str) -> bool:
    return _match(path, TEST_PATTERNS)


def is_code(path: str) -> bool:
    return any(path.endswith(ext) for ext in CODE_EXT)


@dataclass
class TriageResult:
    reviewable: list[FileDiff]
    ignored: list[str] = field(default_factory=list)
    skip_reason: str | None = None
    partial: bool = False


def triage(files: list[FileDiff], extra_ignores: list[str] | None = None,
           max_changed_lines: int = 4000) -> TriageResult:
    ignores = DEFAULT_IGNORES + (extra_ignores or [])
    reviewable, ignored = [], []
    for fd in files:
        if fd.is_binary or fd.status == "deleted" or _match(fd.path, ignores) or not fd.hunks:
            ignored.append(fd.path)
        else:
            reviewable.append(fd)

    if not reviewable:
        return TriageResult([], ignored, "no reviewable files (generated, binary, deleted or lockfiles)")
    if all(_match(fd.path, DOC_PATTERNS) for fd in reviewable):
        return TriageResult([], ignored + [f.path for f in reviewable], "documentation-only change")

    partial = False
    total = sum(f.additions + f.deletions for f in reviewable)
    if total > max_changed_lines:
        partial = True
        kept, budget = [], 0
        for fd in sorted(reviewable, key=lambda f: -(f.additions + f.deletions)):
            size = fd.additions + fd.deletions
            if budget + size <= max_changed_lines or not kept:
                kept.append(fd)
                budget += size
            else:
                ignored.append(fd.path)
        reviewable = sorted(kept, key=lambda f: f.path)
    return TriageResult(reviewable, ignored, None, partial)


def rule_plan(files: list[FileDiff]) -> ReviewPlan:
    """Pick specialists from what actually changed. An LLM may refine this, never widen it arbitrarily."""
    agents: set[AgentName] = {"correctness", "maintainability"}
    focus: dict[str, list[str]] = {}
    code_files = [f for f in files if is_code(f.path)]
    src_files = [f for f in code_files if not is_test(f.path)]
    test_files = [f for f in code_files if is_test(f.path)]
    if code_files:
        agents.add("security")
    if src_files:
        agents.add("tests")
    for f in code_files:
        added = "\n".join(f.added_lines.values()).lower()
        hints = []
        if "for " in added or "while " in added or any(h in added for h in SQL_OR_IO_HINTS):
            agents.add("performance")
            hints.append("loops / I/O")
        if any(k in added for k in ("password", "token", "secret", "auth", "exec", "eval", "sql")):
            hints.append("security-sensitive identifiers")
        if hints:
            focus[f.path] = hints
    if not code_files:
        agents = {"correctness", "maintainability"}
    ordered = [a for a in ALL_AGENTS if a in agents]
    why = f"{len(src_files)} source file(s), {len(test_files)} test file(s) changed"
    return ReviewPlan(agents=ordered, focus=focus, rationale=why)
