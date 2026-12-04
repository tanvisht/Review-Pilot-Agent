"""Offline tests for the eval harness and the fixture freezer."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import httpx
import pytest

EVAL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(EVAL))

import freeze  # noqa: E402
import harness  # noqa: E402


def finding(path, line, end=None, title="t", agent="security"):
    return {"path": path, "line": line, "end_line": end, "title": title, "agent": agent}


def test_fixtures_load_and_are_labelled():
    cases = harness.load_cases()
    assert len(cases) >= 3
    for c in cases:
        assert c.diff.startswith("diff --git")
        assert c.source in {"synthetic", "github"}
        assert c.human_comments


def test_matching_is_one_to_one_within_window():
    humans = [harness.HumanComment("a.py", 10), harness.HumanComment("a.py", 11), harness.HumanComment("b.py", 1)]
    fs = [finding("a.py", 12), finding("b.py", 9)]
    m = harness.match_comments(fs, humans, window=3)
    assert [x["human"] for x in m] == ["a.py:10"]  # a.py:12 used once; b.py too far
    assert m[0]["distance"] == 2


def test_matching_uses_ranges_and_prefers_closest():
    humans = [harness.HumanComment("a.py", 20)]
    fs = [finding("a.py", 23, title="far"), finding("a.py", 15, end=21, title="range")]
    m = harness.match_comments(fs, humans)
    assert m[0]["title"] == "range" and m[0]["distance"] == 0


def test_aggregate_handles_errors_and_empty_denominators():
    ok = harness.CaseResult("a", "synthetic", "dry_run", 2, 4, 1, 0, 2, 1, 0.5, 3.0)
    err = harness.CaseResult("b", "synthetic", "error", 0, 0, 0, 0, 5, 0, 0.1, None, error="boom")
    agg = harness.aggregate([ok, err])
    assert agg["errors"] == 1
    assert agg["invalid_rate_before_repair"] == 0.25
    assert agg["location_recall"] == 0.5  # error cases excluded from the denominator
    assert agg["human_first_review_hours_median"] == 3.0
    assert harness.aggregate([err])["invalid_rate_before_repair"] is None


def test_full_run_with_offline_provider(tmp_path, monkeypatch):
    for k in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "LLM_PROVIDER"):
        monkeypatch.delenv(k, raising=False)
    report = harness.run(provider_name="heuristic")
    assert report["provider"] == "heuristic"
    assert report["corpus"]["synthetic_only"] is True
    agg = report["aggregate"]
    assert agg["cases"] == len(report["cases"]) and agg["errors"] == 0
    assert 0 <= (agg["location_recall"] or 0) <= 1
    # results are traceable
    assert report["engine_version"] and report["config"] == "pipeline"

    assert harness.main(["--provider", "heuristic", "--out", str(tmp_path), "--limit", "1"]) == 0
    written = list(tmp_path.glob("*.json"))
    assert len(written) == 1
    assert json.loads(written[0].read_text())["aggregate"]["cases"] == 1


def test_case_errors_are_recorded_not_raised(monkeypatch):
    class Exploding:
        name = "exploding"

        def refine_plan(self, plan, summary):
            raise RuntimeError("provider down")

        def review(self, task):
            raise RuntimeError("provider down")

        def repair(self, task, invalid):
            return []

    report = harness.run(provider=Exploding(), limit=1)
    assert report["provider"] == "exploding"
    assert report["aggregate"]["cases"] == 1


def _github_transport():
    pr = {"html_url": "https://github.com/acme/w/pull/5", "title": "Fix", "user": {"login": "author"},
          "base": {"sha": "b0"}, "head": {"sha": "h1"}, "created_at": "2026-01-01T10:00:00Z",
          "merged_at": "2026-01-02T00:00:00Z"}
    comments = [
        {"path": "x.py", "line": 3, "body": "bug", "user": {"login": "rev", "type": "User"},
         "created_at": "2026-01-01T12:00:00Z", "in_reply_to_id": None},
        {"path": "x.py", "line": 3, "body": "thanks", "user": {"login": "author", "type": "User"},
         "in_reply_to_id": 1},
        {"path": "x.py", "line": 4, "body": "lint", "user": {"login": "ci[bot]", "type": "Bot"},
         "in_reply_to_id": None},
        {"path": "y.py", "line": None, "original_line": 8, "body": "outdated but real",
         "user": {"login": "rev2", "type": "User"}, "in_reply_to_id": None},
    ]
    reviews = [{"user": {"login": "ci[bot]", "type": "Bot"}, "submitted_at": "2026-01-01T10:05:00Z"},
               {"user": {"login": "rev", "type": "User"}, "submitted_at": "2026-01-01T12:00:00Z"}]

    def handler(req: httpx.Request) -> httpx.Response:
        p = req.url.path
        if p.endswith("/pulls/5") and "diff" in req.headers.get("accept", ""):
            return httpx.Response(200, text="diff --git a/x.py b/x.py\n")
        if p.endswith("/pulls/5"):
            return httpx.Response(200, json=pr)
        if p.endswith("/comments"):
            return httpx.Response(200, json=comments)
        if p.endswith("/reviews"):
            return httpx.Response(200, json=reviews)
        return httpx.Response(404)

    return httpx.MockTransport(handler)


def test_freeze_writes_a_loadable_fixture(tmp_path):
    with httpx.Client(transport=_github_transport()) as client:
        d = freeze.freeze("https://github.com/acme/w/pull/5", tmp_path, client)
    meta = json.loads((d / "case.json").read_text())
    assert meta["source"] == "github" and meta["merged"] is True
    assert [(c["path"], c["line"]) for c in meta["human_comments"]] == [("x.py", 3), ("y.py", 8)]
    assert meta["first_human_review_at"] == "2026-01-01T12:00:00Z"  # bot review ignored

    (case,) = harness.load_cases(tmp_path)
    assert case.id == "acme__w__5" and len(case.human_comments) == 2
    assert harness._hours_between(case.opened_at, case.first_human_review_at) == 2.0


def test_freeze_rejects_non_pr_urls(tmp_path):
    with httpx.Client(transport=_github_transport()) as client, pytest.raises(ValueError):
        freeze.freeze("https://github.com/acme/w/issues/5", tmp_path, client)
