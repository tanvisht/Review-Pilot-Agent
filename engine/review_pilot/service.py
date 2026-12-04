"""Composition root: wires settings -> adapters -> graph, and runs a review."""

from __future__ import annotations

import logging
import os
from typing import Any

from review_pilot.context.retriever import make_retriever
from review_pilot.graph.builder import Emit, ReviewDeps, build_graph
from review_pilot.llm.pydantic_ai_provider import make_provider
from review_pilot.schemas.models import PullRequest, PullRequestRef, ReviewResult
from review_pilot.scm.base import ScmClient, StaticScm, parse_pr_ref
from review_pilot.settings import Settings

log = logging.getLogger(__name__)


def make_scm(settings: Settings) -> ScmClient:
    if settings.github_mcp_command:
        from review_pilot.scm.mcp_github import McpGithubScm

        env = {"GITHUB_TOKEN": settings.github_token} if settings.github_token else {}
        return McpGithubScm(settings.github_mcp_command, env=env)
    from review_pilot.scm.github_rest import GithubRestScm

    return GithubRestScm(settings.github_token)


def make_deps(settings: Settings, scm: ScmClient | None = None, provider=None, emit: Emit | None = None) -> ReviewDeps:
    return ReviewDeps(
        scm=scm or make_scm(settings),
        provider=provider or make_provider(settings.llm_provider, settings.llm_model),
        retriever_factory=lambda: make_retriever(settings.retriever),
        settings=settings,
        emit=emit or (lambda e: None),
    )


def _run_config(ref: PullRequestRef, provider_name: str, thread_id: str | None = None) -> dict[str, Any]:
    cfg: dict[str, Any] = {
        "run_name": f"review {ref.slug}",
        "tags": ["review-pilot", f"repo:{ref.owner}/{ref.repo}", f"provider:{provider_name}"],
        "metadata": {"repo": f"{ref.owner}/{ref.repo}", "pr": ref.number},
    }
    if thread_id:
        cfg["configurable"] = {"thread_id": thread_id}
    if os.environ.get("LANGSMITH_API_KEY") and "LANGSMITH_TRACING" not in os.environ:
        os.environ["LANGSMITH_TRACING"] = "true"
    return cfg


def review_pull_request(pr: str | PullRequestRef, settings: Settings | None = None, *, dry_run: bool = True,
                        scm: ScmClient | None = None, provider=None, emit: Emit | None = None) -> ReviewResult:
    settings = settings or Settings.from_env()
    ref = pr if isinstance(pr, PullRequestRef) else parse_pr_ref(pr)
    if not dry_run and not settings.allow_write:
        raise PermissionError("posting is disabled; set REVIEW_PILOT_ALLOW_WRITE=1 to allow write tools")
    deps = make_deps(settings, scm, provider, emit)
    graph = build_graph(deps)
    final = graph.invoke({"pr_ref": ref, "dry_run": dry_run}, _run_config(ref, deps.provider.name))
    result: ReviewResult = final["result"]
    if deps.emit:
        deps.emit({"type": "result", "result": result.model_dump(mode="json")})
    return result


def review_diff(diff: str, settings: Settings | None = None, *, title: str = "Local diff",
                files: dict[str, str] | None = None, provider=None, emit: Emit | None = None) -> ReviewResult:
    """Review a raw unified diff with no GitHub access at all."""
    settings = settings or Settings.from_env()
    ref = PullRequestRef(owner="local", repo="diff", number=1)
    scm = StaticScm(diff, PullRequest(ref=ref, title=title, head_sha="local"), files)
    return review_pull_request(ref, settings, dry_run=True, scm=scm, provider=provider, emit=emit)
