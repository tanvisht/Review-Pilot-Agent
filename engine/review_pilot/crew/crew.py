"""The specialist crew.

Two execution backends with the same contract (``dict[agent, list[raw finding]]``):

* **CrewAI** (``use_crewai=True`` and ``crewai`` installed): each specialist is a
  CrewAI ``Agent`` with ``output_pydantic=FindingList``; a lead reviewer manages
  delegation when ``process="hierarchical"``.
* **Direct** (default, and always for the offline heuristic provider): specialists
  run concurrently against the configured ``LLMProvider``.

One failing specialist never fails the review; its error is reported instead.
"""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from review_pilot.crew.specialists import SPECIALISTS, SpecialistTask
from review_pilot.llm.base import LLMProvider
from review_pilot.schemas.models import FindingList

log = logging.getLogger(__name__)


@dataclass
class CrewOutput:
    raw: dict[str, list[dict]] = field(default_factory=dict)
    errors: dict[str, str] = field(default_factory=dict)
    backend: str = "direct"


def crewai_available() -> bool:
    try:
        import crewai  # noqa: F401
    except ImportError:
        return False
    return True


class ReviewCrew:
    def __init__(self, provider: LLMProvider, use_crewai: bool = False, crewai_llm: str | None = None,
                 process: str = "sequential", max_workers: int = 5):
        self.provider = provider
        self.use_crewai = use_crewai and crewai_available() and crewai_llm is not None
        self.crewai_llm = crewai_llm
        self.process = process
        self.max_workers = max_workers

    def run(self, tasks: list[SpecialistTask]) -> CrewOutput:
        if not tasks:
            return CrewOutput()
        if self.use_crewai:
            try:
                return self._run_crewai(tasks)
            except Exception as exc:  # degrade to direct execution rather than failing the review
                log.exception("CrewAI execution failed; falling back to direct specialists")
                out = self._run_direct(tasks)
                out.errors["crew"] = f"crewai failed, used direct backend: {exc}"
                return out
        return self._run_direct(tasks)

    def _run_direct(self, tasks: list[SpecialistTask]) -> CrewOutput:
        out = CrewOutput(backend="direct")

        def one(t: SpecialistTask):
            return t.agent, self.provider.review(t)

        with ThreadPoolExecutor(max_workers=min(self.max_workers, len(tasks))) as pool:
            futures = {pool.submit(one, t): t.agent for t in tasks}
            for fut, agent in futures.items():
                try:
                    _, raw = fut.result()
                    out.raw[agent] = list(raw)
                except Exception as exc:
                    log.warning("specialist %s failed: %s", agent, exc)
                    out.raw[agent] = []
                    out.errors[agent] = str(exc)
        return out

    def _run_crewai(self, tasks: list[SpecialistTask]) -> CrewOutput:  # pragma: no cover - needs crewai + keys
        from crewai import Agent, Crew, Process, Task

        agents, ctasks, inputs = [], [], {}
        for t in tasks:
            spec = SPECIALISTS[t.agent]
            agent = Agent(role=spec.role, goal=spec.goal, backstory=spec.backstory, llm=self.crewai_llm,
                          allow_delegation=False, verbose=False)
            key = f"prompt_{t.agent}"
            inputs[key] = t.prompt()
            ctasks.append(Task(description="{" + key + "}",
                               expected_output="A FindingList with zero or more findings.",
                               agent=agent, output_pydantic=FindingList))
            agents.append(agent)

        kwargs = {}
        if self.process == "hierarchical" and len(agents) > 1:
            kwargs = {"process": Process.hierarchical, "manager_llm": self.crewai_llm}
        else:
            kwargs = {"process": Process.sequential}
        crew = Crew(agents=agents, tasks=ctasks, verbose=False, **kwargs)
        crew.kickoff(inputs=inputs)

        out = CrewOutput(backend=f"crewai:{kwargs['process'].value}")
        for t, ct in zip(tasks, ctasks):
            parsed = getattr(ct.output, "pydantic", None) if ct.output else None
            if isinstance(parsed, FindingList):
                out.raw[t.agent] = [{**f.model_dump(mode="json"), "agent": t.agent} for f in parsed.findings]
            else:
                out.raw[t.agent] = []
                out.errors[t.agent] = "crewai task returned no structured output"
        return out
