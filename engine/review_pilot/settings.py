"""Runtime configuration, read from the environment."""

from __future__ import annotations

import os

from pydantic import BaseModel, Field

from review_pilot.schemas.models import Severity


def _bool(v: str | None, default: bool = False) -> bool:
    return default if v is None else v.strip().lower() in {"1", "true", "yes", "on"}


class Settings(BaseModel):
    llm_provider: str = "heuristic"
    llm_model: str | None = None
    github_token: str | None = None
    github_mcp_command: str | None = Field(default=None, description="e.g. 'node ../mcp-github/dist/index.js'")
    allow_write: bool = False
    max_comments: int = 15
    severity_floor: Severity = Severity.nit
    max_changed_lines: int = 4000
    max_repair_attempts: int = 1
    hitl_blockers: bool = False
    use_crewai: bool = False
    crewai_llm: str | None = None
    crew_process: str = "sequential"
    retriever: str = "keyword"
    context_files_limit: int = 8
    extra_ignores: list[str] = Field(default_factory=list)

    @classmethod
    def from_env(cls, **overrides) -> "Settings":
        env = os.environ
        provider = (env.get("LLM_PROVIDER") or "").strip() or None
        if provider is None:
            provider = ("anthropic" if env.get("ANTHROPIC_API_KEY")
                        else "openai" if env.get("OPENAI_API_KEY") else "heuristic")
        data = dict(
            llm_provider=provider,
            llm_model=env.get("LLM_MODEL") or None,
            github_token=env.get("GITHUB_TOKEN") or None,
            github_mcp_command=env.get("GITHUB_MCP_COMMAND") or None,
            allow_write=_bool(env.get("REVIEW_PILOT_ALLOW_WRITE")),
            max_comments=int(env.get("MAX_COMMENTS", 15)),
            severity_floor=Severity(env.get("SEVERITY_FLOOR", "nit")),
            max_changed_lines=int(env.get("MAX_CHANGED_LINES", 4000)),
            hitl_blockers=_bool(env.get("HITL_BLOCKERS")),
            use_crewai=_bool(env.get("USE_CREWAI")),
            crewai_llm=env.get("CREWAI_LLM") or None,
            crew_process=env.get("CREW_PROCESS", "sequential"),
            retriever=env.get("RETRIEVER", "keyword"),
            extra_ignores=[p for p in env.get("REVIEW_IGNORE", "").split(",") if p.strip()],
        )
        data.update(overrides)
        return cls(**data)
