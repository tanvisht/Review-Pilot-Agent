import pytest

from review_pilot.review.aggregator import aggregate, dedupe, summarize, to_comment, verdict
from review_pilot.review.triage import rule_plan, triage
from review_pilot.review.validator import validate_findings
from review_pilot.schemas.models import Finding, Severity, coerce_findings


def mk(**kw) -> Finding:
    base = dict(agent="correctness", path="app/db.py", line=6, severity="major", confidence=0.8,
                title="SQL built with f-string", rationale="User input is interpolated into SQL text directly.")
    base.update(kw)
    return Finding.model_validate(base)


# ---------- structural ----------

def test_coerce_findings_splits_valid_and_invalid():
    ok, bad = coerce_findings([
        mk().model_dump(),
        {"agent": "correctness", "path": "x", "line": 0, "severity": "huge", "confidence": 2,
         "title": "t", "rationale": "short"},
        {"agent": "wizard"},
    ])
    assert len(ok) == 1 and len(bad) == 2
    assert all(b.stage == "structural" for b in bad)
    assert any("severity" in e for e in bad[0].errors)


def test_end_line_before_line_rejected():
    with pytest.raises(ValueError):
        mk(line=10, end_line=9)


def test_extra_fields_forbidden():
    with pytest.raises(ValueError):
        Finding.model_validate({**mk().model_dump(), "approve": True})


# ---------- semantic ----------

@pytest.mark.parametrize("kw,expect_valid", [
    ({}, True),
    ({"path": "app/nope.py"}, False),
    ({"path": "old.py", "line": 1}, False),          # deleted file
    ({"line": 20}, False),                           # between hunks
    ({"line": 5, "end_line": 6}, True),              # range inside hunk
    ({"line": 12, "end_line": 25}, False),           # range across hunks
    ({"line": 6, "suggestion": ""}, False),
    ({"line": 2, "suggestion": "import pickle"}, False),  # no-op suggestion
    ({"line": 2, "suggestion": "import json"}, True),
])
def test_semantic_validation(sample_files, kw, expect_valid):
    report = validate_findings([mk(**kw)], sample_files)
    assert (len(report.valid) == 1) is expect_valid, report.invalid


def test_unknown_references_rejected(sample_files):
    report = validate_findings([mk(references=["ctx-1", "ctx-404"])], sample_files, known_refs={"ctx-1"})
    assert report.invalid and "ctx-404" in report.invalid[0].errors[0]


# ---------- aggregation ----------

def test_dedupe_keeps_highest_score():
    a = mk(agent="security", severity="blocker", confidence=0.9, title="SQL injection via f-string")
    b = mk(agent="correctness", severity="major", confidence=0.9, title="SQL injection in f-string query", line=5)
    c = mk(path="app/config.py", line=1, title="Hardcoded API key")
    out = dedupe([b, a, c])
    assert a in out and b not in out and c in out


def test_aggregate_budget_never_drops_blockers():
    blockers = [mk(severity="blocker", line=i, title=f"blocker number {i} distinct{i}") for i in range(1, 5)]
    nits = [mk(severity="nit", line=i + 1, title=f"style nit {i} unique{i}", path=f"f{i}.py") for i in range(10)]
    res = aggregate(blockers + nits, max_comments=3)
    assert sum(f.severity is Severity.blocker for f in res.findings) == 4
    assert len(res.findings) == 4 and res.over_budget == 10


def test_aggregate_severity_floor_and_order():
    fs = [mk(severity="nit", title="aaa nit"), mk(severity="blocker", line=2, title="bbb blocker"),
          mk(severity="minor", line=12, title="ccc minor")]
    res = aggregate(fs, severity_floor=Severity.minor)
    assert [f.severity.value for f in res.findings] == ["blocker", "minor"]
    assert res.below_floor == 1


def test_verdict_and_summary():
    assert verdict([mk(severity="blocker")]) == "REQUEST_CHANGES"
    assert verdict([mk()]) == "COMMENT"
    s = summarize([mk(), mk(severity="nit")], files_reviewed=2, partial=True, dropped=3)
    assert "1 major, 1 nit" in s and "size budget" in s and "3 candidate" in s
    assert summarize([], 1, False, 0).startswith("No issues")


def test_to_comment_multiline_with_suggestion():
    c = to_comment(mk(line=5, end_line=6, suggestion="x = 1\n"))
    assert c.start_line == 5 and c.line == 6
    assert "```suggestion\nx = 1\n```" in c.body


# ---------- triage ----------

def test_triage_ignores_lockfiles_and_deleted(sample_files):
    res = triage(sample_files)
    assert [f.path for f in res.reviewable] == ["app/db.py", "app/config.py"]
    assert "package-lock.json" in res.ignored and "old.py" in res.ignored
    assert res.skip_reason is None


def test_triage_docs_only():
    from review_pilot.diff.parser import parse_unified_diff
    files = parse_unified_diff("--- a/README.md\n+++ b/README.md\n@@ -1 +1 @@\n-a\n+b\n")
    assert triage(files).skip_reason == "documentation-only change"


def test_triage_size_budget_marks_partial(sample_files):
    res = triage(sample_files, max_changed_lines=5)
    assert res.partial and [f.path for f in res.reviewable] == ["app/db.py"]


def test_rule_plan_selects_specialists(sample_files):
    plan = rule_plan(triage(sample_files).reviewable)
    assert plan.agents == ["correctness", "security", "performance", "tests", "maintainability"]
    assert "app/db.py" in plan.focus
