"""PydanticAI-backed provider: schema-constrained LLM output with automatic retries.

PydanticAI enforces the structural contract (``FindingList``) and feeds
validation errors back to the model. Our semantic validator still runs
afterwards in the graph.
"""

from __future__ import annotations

import logging
from typing import Any

from review_pilot.crew.specialists import SPECIALISTS, SpecialistTask
from review_pilot.llm.base import narrow_plan, repair_prompt
from review_pilot.schemas.models import FindingList, InvalidFinding, ReviewPlan

log = logging.getLogger(__name__)

DEFAULT_MODELS = {
    "anthropic": "anthropic:claude-sonnet-5-5",
    "openai": "openai:gpt-4o",
}


class PydanticAIProvider:
    def __init__(self, model: Any, retries: int = 2):
        try:
            from pydantic_ai import Agent
        except ImportError as exc:  # pragma: no cover - exercised only without the extra
            raise RuntimeError("pip install 'review-pilot[llm]' to use LLM providers") from exc
        self._Agent = Agent
        self.model = model
        self.retries = retries
        self.name = f"pydantic-ai:{model if isinstance(model, str) else type(model).__name__}"
        self._agents: dict[str, Any] = {}
        self.structural_retries = 0

    def _agent(self, key: str, instructions: str, output_type) -> Any:
        if key not in self._agents:
            self._agents[key] = self._Agent(self.model, output_type=output_type,
                                            instructions=instructions, retries=self.retries)
        return self._agents[key]

    def _run(self, agent, prompt: str):
        result = agent.run_sync(prompt)
        return result.output

    def review(self, task: SpecialistTask) -> list[dict]:
        spec = SPECIALISTS[task.agent]
        agent = self._agent(task.agent, f"{spec.backstory} You only report issues in your area: {spec.goal}",
                            FindingList)
        out: FindingList = self._run(agent, task.prompt())
        # Force provenance: a specialist cannot speak for another agent.
        return [{**f.model_dump(mode="json"), "agent": task.agent} for f in out.findings]

    def repair(self, task: SpecialistTask, invalid: list[InvalidFinding]) -> list[dict]:
        if not invalid:
            return []
        agent = self._agent(f"{task.agent}:repair", "You fix rejected code-review findings.", FindingList)
        out: FindingList = self._run(agent, repair_prompt(task, invalid))
        return [{**f.model_dump(mode="json"), "agent": task.agent} for f in out.findings]

    def refine_plan(self, plan: ReviewPlan, task_summary: str) -> ReviewPlan:
        agent = self._agent("planner", "You decide which code-review specialists are worth running.", ReviewPlan)
        prompt = (f"Candidate specialists: {plan.agents}. Drop any that clearly add no value for this change; "
                  f"add focus hints per file.\n\n{task_summary}")
        try:
            proposed: ReviewPlan = self._run(agent, prompt)
        except Exception as exc:  # planning is an optimisation; never fail the review on it
            log.warning("plan refinement failed, using rule plan: %s", exc)
            return plan
        return narrow_plan(plan, proposed)


def make_provider(provider: str, model: str | None = None):
    """Factory used by settings/CLI."""
    from review_pilot.llm.heuristic import HeuristicProvider

    if provider in ("heuristic", "fake", "offline"):
        return HeuristicProvider()
    if provider == "ollama":
        from pydantic_ai.models.openai import OpenAIChatModel  # type: ignore
        from pydantic_ai.providers.ollama import OllamaProvider  # type: ignore

        return PydanticAIProvider(OpenAIChatModel(model or "llama3.1", provider=OllamaProvider()))
    if provider in DEFAULT_MODELS:
        m = model or DEFAULT_MODELS[provider]
        if ":" not in m:
            m = f"{provider}:{m}"
        return PydanticAIProvider(m)
    raise ValueError(f"unknown LLM provider '{provider}'")
