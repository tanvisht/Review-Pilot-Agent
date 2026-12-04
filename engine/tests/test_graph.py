"""End-to-end graph behaviour with offline providers and an in-memory SCM."""

import pytest
from langgraph.checkpoint.memory import MemorySaver
from langgraph.types import Command

from review_pilot.graph.builder import build_graph
from review_pilot.llm.heuristic import HeuristicProvider
from review_pilot.schemas.models import PullRequest, PullRequestRef, ReviewPlan
from review_pilot.scm.base import StaticScm
from review_pilot.service import make_deps, review_diff, review_pull_request
from review_pilot.settings import Settings

REF = PullRequestRef(owner="acme", repo="shop", number=7)


def scm_for(diff, head="abc123", files=None):
    return StaticScm(diff, PullRequest(ref=REF, title="Add sessions", head_sha=head), files)


def settings(**kw):
    return Settings(llm_provider="heuristic", **kw)


class ScriptedProvider:
    """Returns pre-baked output per agent; records repair requests."""

    name = "scripted"

    def __init__(self, review_out, repair_out=None, fail_agents=()):
        self.review_out, self.repair_out = review_out, repair_out or {}
        self.fail_agents = set(fail_agents)
        self.repair_calls = []

    def review(self, task):
        if task.agent in self.fail_agents:
            raise RuntimeError("model overloaded")
        return list(self.review_out.get(task.agent, []))

    def repair(self, task, invalid):
        self.repair_calls.append((task.agent, [i.errors for i in invalid]))
        return list(self.repair_out.get(task.agent, []))

    def refine_plan(self, plan, summary):
        return plan


def F(agent="correctness", path="app/db.py", line=6, sev="major", title="Some real problem here", **kw):
    return {"agent": agent, "path": path, "line": line, "severity": sev, "confidence": 0.8, "title": title,
            "rationale": "A sufficiently detailed rationale for the finding.", **kw}


def test_heuristic_end_to_end_dry_run(sample_diff_text):
    events = []
    result = review_diff(sample_diff_text, settings(), emit=events.append)
    got = {(f.agent, f.path, f.line, f.severity.value) for f in result.findings}
    assert ("security", "app/db.py", 6, "blocker") in got          # SQL f-string
    assert ("security", "app/db.py", 10, "major") in got           # pickle.loads
    assert ("security", "app/config.py", 1, "blocker") in got      # hardcoded key
    assert ("correctness", "app/db.py", 31, "major") in got        # bare except
    assert ("performance", "app/db.py", 28, "major") in got        # query in loop
    assert ("tests", "app/db.py", 5, "minor") in got               # no tests
    assert result.status == "dry_run" and result.verdict == "REQUEST_CHANGES"
    assert result.metrics["invalid_before_repair"] == 0
    nodes = [e["node"] for e in events if e.get("status") == "end"]
    assert nodes == ["fetch_pr", "triage", "plan", "retrieve_context", "crew_review", "validate", "aggregate"]
    assert events[-1]["type"] == "result"


def test_docs_only_pr_is_skipped():
    diff = "--- a/README.md\n+++ b/README.md\n@@ -1 +1 @@\n-a\n+b\n"
    r = review_diff(diff, settings())
    assert r.status == "skipped" and r.skipped_reason == "documentation-only change"


def test_invalid_findings_are_repaired_then_counted(sample_diff_text):
    provider = ScriptedProvider(
        review_out={"correctness": [F(), F(line=20, title="Anchored between hunks"),
                                    F(path="ghost.py", title="Hallucinated file"),
                                    {"agent": "correctness", "path": "app/db.py"}]},
        repair_out={"correctness": [F(line=25, title="Re-anchored onto a valid line")]},
    )
    deps = make_deps(settings(), scm_for(sample_diff_text), provider)
    out = build_graph(deps).invoke({"pr_ref": REF, "dry_run": True})
    m = out["result"].metrics
    assert m["invalid_before_repair"] == 3
    assert m["invalid_after_repair"] == 2
    assert m["repair_attempts"] == 1
    assert {f.line for f in out["result"].findings} == {6, 25}
    assert len(provider.repair_calls) == 1  # the agent-less structural failure cannot be routed


def test_repair_is_bounded(sample_diff_text):
    provider = ScriptedProvider(review_out={"correctness": [F(line=20)]},
                                repair_out={"correctness": [F(line=20)]})  # repairs badly, forever
    deps = make_deps(settings(max_repair_attempts=2), scm_for(sample_diff_text), provider)
    out = build_graph(deps).invoke({"pr_ref": REF, "dry_run": True})
    assert out["repair_attempts"] == 2 and out["result"].findings == []
    assert out["result"].metrics["invalid_after_repair"] == 1


def test_one_failing_specialist_does_not_fail_review(sample_diff_text):
    provider = ScriptedProvider(review_out={"correctness": [F()]}, fail_agents={"security"})
    deps = make_deps(settings(), scm_for(sample_diff_text), provider)
    out = build_graph(deps).invoke({"pr_ref": REF, "dry_run": True})
    assert out["crew_errors"] == {"security": "model overloaded"}
    assert len(out["result"].findings) == 1


def test_posting_requires_allow_write(sample_diff_text):
    with pytest.raises(PermissionError):
        review_pull_request(REF, settings(), dry_run=False, scm=scm_for(sample_diff_text))


def test_post_review_sends_validated_comments(sample_diff_text):
    scm = scm_for(sample_diff_text)
    r = review_pull_request(REF, settings(allow_write=True), dry_run=False, scm=scm,
                            provider=HeuristicProvider())
    assert r.status == "posted"
    [posted] = scm.posted
    assert posted["event"] == "REQUEST_CHANGES" and posted["head_sha"] == "abc123"
    assert len(posted["comments"]) == len(r.findings) == r.metrics["posted_comments"]


def test_stale_head_is_not_posted(sample_diff_text):
    class MovingScm(StaticScm):
        calls = 0

        def get_pull_request(self, ref):
            self.calls += 1
            return self.pr if self.calls == 1 else self.pr.model_copy(update={"head_sha": "force-pushed"})

    scm = MovingScm(sample_diff_text, PullRequest(ref=REF, head_sha="abc123"))
    r = review_pull_request(REF, settings(allow_write=True), dry_run=False, scm=scm)
    assert r.status == "stale" and scm.posted == []


@pytest.mark.parametrize("approved,status,posts", [(True, "posted", 1), (False, "rejected", 0)])
def test_human_gate_interrupt_and_resume(sample_diff_text, approved, status, posts):
    scm = scm_for(sample_diff_text)
    deps = make_deps(settings(allow_write=True, hitl_blockers=True), scm, HeuristicProvider())
    graph = build_graph(deps, checkpointer=MemorySaver())
    cfg = {"configurable": {"thread_id": f"acme/shop#7@abc123-{approved}"}}
    first = graph.invoke({"pr_ref": REF, "dry_run": False}, cfg)
    assert "__interrupt__" in first and scm.posted == []
    final = graph.invoke(Command(resume={"approved": approved}), cfg)
    assert final["result"].status == status and len(scm.posted) == posts


def test_context_is_retrieved_and_references_validated(sample_diff_text):
    files = {"app/db.py": "import sqlite3\n\ndef get_user(conn, user_id):\n    return conn.execute('...')\n" * 3}
    provider = ScriptedProvider(review_out={
        "correctness": [F(references=["app/db.py:1"]), F(line=25, title="Bogus reference", references=["nope:1"])]})
    deps = make_deps(settings(max_repair_attempts=0), scm_for(sample_diff_text, files=files), provider)
    out = build_graph(deps).invoke({"pr_ref": REF, "dry_run": True})
    assert out["context"] and out["context"][0].path == "app/db.py"
    assert [f.line for f in out["result"].findings] == [6]


def test_plan_refinement_cannot_add_agents(sample_diff_text):
    class Greedy(ScriptedProvider):
        def refine_plan(self, plan, summary):
            from review_pilot.llm.base import narrow_plan
            return narrow_plan(plan, ReviewPlan(agents=["security"]))

    deps = make_deps(settings(), scm_for("--- a/x.py\n+++ b/x.py\n@@ -1 +1 @@\n-a\n+b\n"), Greedy({}))
    out = build_graph(deps).invoke({"pr_ref": REF, "dry_run": True})
    assert out["plan"].agents == ["security"]
