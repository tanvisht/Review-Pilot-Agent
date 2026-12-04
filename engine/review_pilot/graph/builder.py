r"""The review graph (LangGraph).

fetch_pr -> triage -(skip)-> END
                  \-> plan -> retrieve_context -> crew_review -> validate <-> repair
                                                                  \-> aggregate -> [human_gate] -> post_review -> END
"""

from __future__ import annotations

import time
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any, Callable

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from review_pilot.context.retriever import Retriever, queries_from_diff
from review_pilot.crew.crew import ReviewCrew
from review_pilot.crew.specialists import SpecialistTask
from review_pilot.diff.parser import parse_unified_diff
from review_pilot.graph.state import ReviewState, files_of
from review_pilot.llm.base import LLMProvider
from review_pilot.review.aggregator import aggregate, summarize, to_comment, verdict
from review_pilot.review.triage import rule_plan, triage
from review_pilot.review.validator import validate_findings
from review_pilot.schemas.models import InvalidFinding, ReviewResult, Severity, coerce_findings
from review_pilot.scm.base import ScmClient
from review_pilot.settings import Settings

Emit = Callable[[dict], None]


@dataclass
class ReviewDeps:
    scm: ScmClient
    provider: LLMProvider
    retriever_factory: Callable[[], Retriever]
    settings: Settings
    crew: ReviewCrew | None = None
    emit: Emit = field(default=lambda e: None)

    def __post_init__(self):
        if self.crew is None:
            self.crew = ReviewCrew(self.provider, use_crewai=self.settings.use_crewai,
                                   crewai_llm=self.settings.crewai_llm, process=self.settings.crew_process)


def build_tasks(state: ReviewState) -> list[SpecialistTask]:
    files = files_of(state)
    pr = state["pr"]
    plan = state["plan"]
    all_paths = [f.path for f in files_of(state, only_reviewable=False)]
    return [SpecialistTask(agent=a, pr_title=pr.title, pr_body=pr.body, files=files,
                           context=state.get("context", []), focus=plan.focus,
                           other_paths=[p for p in all_paths if p not in {f.path for f in files}])
            for a in plan.agents]


def build_graph(deps: ReviewDeps, checkpointer: Any = None):
    s = deps.settings

    def timed(name: str, fn):
        def wrapper(state: ReviewState):
            deps.emit({"type": "node", "node": name, "status": "start"})
            t0 = time.perf_counter()
            try:
                update = fn(state) or {}
            except Exception as exc:
                deps.emit({"type": "node", "node": name, "status": "error", "error": str(exc)})
                raise
            ms = int((time.perf_counter() - t0) * 1000)
            deps.emit({"type": "node", "node": name, "status": "end", "ms": ms, "info": _info(name, update)})
            return update
        wrapper.__name__ = name
        return wrapper

    # ---------------- nodes ----------------
    def fetch_pr(state: ReviewState):
        ref = state["pr_ref"]
        pr = deps.scm.get_pull_request(ref)
        diff_text = deps.scm.get_diff(ref)
        parse_unified_diff(diff_text)  # fail fast on malformed diffs
        return {"pr": pr, "diff_text": diff_text, "repair_attempts": 0, "valid": [], "invalid": [],
                "recovered_by_repair": 0}

    def triage_node(state: ReviewState):
        res = triage(files_of(state, only_reviewable=False), s.extra_ignores, s.max_changed_lines)
        update = {"reviewable": [f.path for f in res.reviewable], "ignored": res.ignored,
                  "partial": res.partial, "skip_reason": res.skip_reason}
        if res.skip_reason:
            update["result"] = ReviewResult(pr=state["pr"], status="skipped", skipped_reason=res.skip_reason,
                                            summary=f"Skipped: {res.skip_reason}.")
        return update

    def plan_node(state: ReviewState):
        files = files_of(state)
        plan = rule_plan(files)
        summary = "\n".join(f"{f.path}: +{f.additions}/-{f.deletions}" for f in files)
        return {"plan": deps.provider.refine_plan(plan, f"PR: {state['pr'].title}\n{summary}")}

    def retrieve_context(state: ReviewState):
        files = files_of(state)
        queries = queries_from_diff(files)
        if not queries:
            return {"context": []}
        retriever = deps.retriever_factory()
        docs: dict[str, str] = {}
        sha = state["pr"].head_sha
        for fd in files[: s.context_files_limit]:
            text = deps.scm.get_file(state["pr_ref"], fd.path, sha)
            if text:
                docs[fd.path] = text
        if not docs:
            return {"context": []}
        retriever.add_documents(docs)
        return {"context": retriever.retrieve(queries)}

    def crew_review(state: ReviewState):
        out = deps.crew.run(build_tasks(state))
        raw = [item for agent in state["plan"].agents for item in out.raw.get(agent, [])]
        return {"pending_raw": raw, "crew_errors": out.errors, "crew_backend": out.backend,
                "candidates_total": len(raw)}

    def validate(state: ReviewState):
        ok, structural_bad = coerce_findings(state.get("pending_raw", []))
        refs = {c.id for c in state.get("context", [])}
        report = validate_findings(ok, files_of(state), known_refs=refs)
        bad = structural_bad + report.invalid
        update: dict = {"valid": list(state.get("valid", [])) + report.valid, "invalid": bad, "pending_raw": []}
        if state.get("repair_attempts", 0) == 0:
            update["invalid_before_repair"] = len(bad)
        else:
            update["recovered_by_repair"] = state.get("recovered_by_repair", 0) + len(report.valid)
        return update

    def route_after_validate(state: ReviewState) -> str:
        if state.get("invalid") and state.get("repair_attempts", 0) < s.max_repair_attempts:
            return "repair"
        return "aggregate"

    def repair(state: ReviewState):
        by_agent: dict[str, list[InvalidFinding]] = defaultdict(list)
        for inv in state["invalid"]:
            agent = inv.raw.get("agent") if isinstance(inv.raw, dict) else None
            if agent in state["plan"].agents:
                by_agent[agent].append(inv)
        tasks = {t.agent: t for t in build_tasks(state)}
        pending: list[dict] = []
        for agent, invs in by_agent.items():
            try:
                pending += [{**r, "agent": agent} for r in deps.provider.repair(tasks[agent], invs)]
            except Exception as exc:  # a failed repair just means those findings are dropped
                deps.emit({"type": "warning", "node": "repair", "agent": agent, "error": str(exc)})
        return {"pending_raw": pending, "repair_attempts": state.get("repair_attempts", 0) + 1}

    def aggregate_node(state: ReviewState):
        agg = aggregate(state.get("valid", []), s.max_comments, s.severity_floor)
        before = state.get("invalid_before_repair", 0)
        after = max(0, before - state.get("recovered_by_repair", 0))
        dropped = state.get("invalid", [])
        reviewed = len(state.get("reviewable", []))
        result = ReviewResult(
            pr=state["pr"], status="dry_run", verdict=verdict(agg.findings),
            summary=summarize(agg.findings, reviewed, state.get("partial", False), after),
            findings=agg.findings, dropped=dropped, partial=state.get("partial", False),
            metrics={"candidates": state.get("candidates_total", 0), "invalid_before_repair": before,
                     "invalid_after_repair": after, "duplicates": agg.duplicates,
                     "over_budget": agg.over_budget, "below_floor": agg.below_floor,
                     "files_reviewed": reviewed, "context_chunks": len(state.get("context", [])),
                     "repair_attempts": state.get("repair_attempts", 0)},
        )
        return {"final": agg.findings, "result": result}

    def route_after_aggregate(state: ReviewState) -> str:
        if state.get("dry_run", True):
            return END
        if s.hitl_blockers and any(f.severity is Severity.blocker for f in state["final"]):
            return "human_gate"
        return "post_review"

    def human_gate(state: ReviewState):
        decision = interrupt({"question": "Post this review with blocker findings?",
                              "pr": state["pr"].ref.slug,
                              "findings": [f.model_dump(mode="json") for f in state["final"]]})
        approved = bool(decision.get("approved") if isinstance(decision, dict) else decision)
        update: dict = {"approved": approved}
        if not approved:
            update["result"] = state["result"].model_copy(update={"status": "rejected"})
        return update

    def route_after_gate(state: ReviewState) -> str:
        return "post_review" if state.get("approved") else END

    def post_review(state: ReviewState):
        pr = state["pr"]
        current = deps.scm.get_pull_request(state["pr_ref"])
        if current.head_sha and pr.head_sha and current.head_sha != pr.head_sha:
            return {"result": state["result"].model_copy(update={"status": "stale"})}
        result = state["result"]
        comments = [to_comment(f) for f in state["final"]]
        body = result.summary + "\n\n<sub>Generated by Review Pilot</sub>"
        review_id = deps.scm.create_review(state["pr_ref"], pr.head_sha, body, result.verdict, comments)
        metrics = {**result.metrics, "posted_comments": len(comments)}
        return {"result": result.model_copy(update={"status": "posted", "metrics": metrics,
                                                    "summary": result.summary + f" (review {review_id})"})}

    # ---------------- wiring ----------------
    g = StateGraph(ReviewState)
    for name, fn in [("fetch_pr", fetch_pr), ("triage", triage_node), ("plan", plan_node),
                     ("retrieve_context", retrieve_context), ("crew_review", crew_review),
                     ("validate", validate), ("repair", repair), ("aggregate", aggregate_node),
                     ("human_gate", human_gate), ("post_review", post_review)]:
        g.add_node(name, timed(name, fn))

    g.add_edge(START, "fetch_pr")
    g.add_edge("fetch_pr", "triage")
    g.add_conditional_edges("triage", lambda st: END if st.get("skip_reason") else "plan", ["plan", END])
    g.add_edge("plan", "retrieve_context")
    g.add_edge("retrieve_context", "crew_review")
    g.add_edge("crew_review", "validate")
    g.add_conditional_edges("validate", route_after_validate, ["repair", "aggregate"])
    g.add_edge("repair", "validate")
    g.add_conditional_edges("aggregate", route_after_aggregate, ["human_gate", "post_review", END])
    g.add_conditional_edges("human_gate", route_after_gate, ["post_review", END])
    g.add_edge("post_review", END)
    return g.compile(checkpointer=checkpointer)


def _info(name: str, update: dict) -> dict:
    """Small, UI-friendly summary of what a node produced."""
    if name == "fetch_pr" and "pr" in update:
        return {"title": update["pr"].title, "head_sha": update["pr"].head_sha[:7]}
    if name == "triage":
        return {"reviewable": len(update.get("reviewable", [])), "ignored": len(update.get("ignored", [])),
                "skip_reason": update.get("skip_reason"), "partial": update.get("partial")}
    if name == "plan" and "plan" in update:
        return {"agents": update["plan"].agents}
    if name == "retrieve_context":
        return {"chunks": len(update.get("context", []))}
    if name == "crew_review":
        return {"candidates": update.get("candidates_total"), "backend": update.get("crew_backend"),
                "errors": update.get("crew_errors")}
    if name == "validate":
        return {"valid_total": len(update.get("valid", [])), "invalid": len(update.get("invalid", []))}
    if name == "repair":
        return {"resubmitted": len(update.get("pending_raw", []))}
    if name in ("aggregate", "post_review") and "result" in update:
        r = update["result"]
        return {"status": r.status, "verdict": r.verdict, "findings": len(r.findings)}
    return {}
