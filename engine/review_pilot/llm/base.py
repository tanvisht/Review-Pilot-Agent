"""LLM provider port.

Providers return *raw* dicts on purpose: structural validation happens in our
code so that invalid output is measurable, regardless of which provider ran.
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from review_pilot.crew.specialists import SpecialistTask
from review_pilot.schemas.models import AgentName, InvalidFinding, ReviewPlan


@runtime_checkable
class LLMProvider(Protocol):
    name: str

    def review(self, task: SpecialistTask) -> list[dict]:
        """Return candidate findings for one specialist."""

    def repair(self, task: SpecialistTask, invalid: list[InvalidFinding]) -> list[dict]:
        """Given findings that failed validation (with reasons), return corrected findings."""

    def refine_plan(self, plan: ReviewPlan, task_summary: str) -> ReviewPlan:
        """Optionally narrow the rule-based plan. Must not add agents outside the plan."""


def narrow_plan(rule: ReviewPlan, proposed: ReviewPlan) -> ReviewPlan:
    """Guard: an LLM may only drop agents from the rule plan, never invent new ones."""
    agents = [a for a in rule.agents if a in set(proposed.agents)] or list(rule.agents)
    focus = {**rule.focus, **proposed.focus}
    return ReviewPlan(agents=agents, focus=focus, rationale=proposed.rationale or rule.rationale)


def repair_prompt(task: SpecialistTask, invalid: list[InvalidFinding]) -> str:
    lines = [task.prompt(), "", "Some of your previous findings were rejected by the validator:"]
    for inv in invalid:
        lines.append(f"- finding: {inv.raw}\n  errors: {inv.errors}")
    lines.append("Return corrected findings only for issues that are real and can be anchored to a valid "
                 "line. Drop any finding that cannot be fixed.")
    return "\n".join(lines)


AGENT_NAMES: tuple[AgentName, ...] = ("correctness", "security", "performance", "tests", "maintainability")
