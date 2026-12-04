"""Evaluation harness: replay frozen PR fixtures through the review engine and score them.

    python eval/harness.py                       # all fixtures, provider from env (heuristic if no key)
    python eval/harness.py --provider anthropic --model claude-sonnet-5-5
    python eval/harness.py --config no-repair    # ablation: validator runs, repair loop disabled

Each fixture directory holds ``case.json`` + ``pr.diff`` (see eval/README.md). Results are
written to ``eval/results/<timestamp>-<provider>-<config>.json`` together with the git SHA,
engine version, provider, model and config, so every number is traceable to a run.

Metrics (all computed, never hand-entered):
- invalid_rate_before_repair / after_repair: invalid candidate findings / all candidates.
- location_recall: human comments with a finding on the same path within +/-window lines.
  This is a *location-only* upper bound; the README's LLM-judge agreement step is not
  applied unless --judge is implemented and enabled.
- findings_per_pr, engine_seconds (wall clock per PR).
- human_first_review_hours: only for cases that carry both timestamps.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from statistics import mean, median

HERE = Path(__file__).resolve().parent
DEFAULT_FIXTURES = HERE / "fixtures"
DEFAULT_RESULTS = HERE / "results"


@dataclass
class HumanComment:
    path: str
    line: int
    body: str = ""


@dataclass
class Case:
    id: str
    diff: str
    title: str = ""
    source: str = "unknown"
    language: str = ""
    human_comments: list[HumanComment] = field(default_factory=list)
    files: dict[str, str] = field(default_factory=dict)
    opened_at: str | None = None
    first_human_review_at: str | None = None


@dataclass
class CaseResult:
    id: str
    source: str
    status: str
    findings: int
    candidates: int
    invalid_before_repair: int
    invalid_after_repair: int
    human_comments: int
    matched_human_comments: int
    engine_seconds: float
    human_first_review_hours: float | None
    matches: list[dict] = field(default_factory=list)
    error: str | None = None


def load_cases(root: Path = DEFAULT_FIXTURES) -> list[Case]:
    cases = []
    for meta_path in sorted(root.glob("*/case.json")):
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        diff = (meta_path.parent / meta.get("diff_file", "pr.diff")).read_text(encoding="utf-8")
        cases.append(Case(
            id=meta.get("id", meta_path.parent.name),
            diff=diff,
            title=meta.get("title", ""),
            source=meta.get("source", "unknown"),
            language=meta.get("language", ""),
            human_comments=[HumanComment(c["path"], int(c["line"]), c.get("body", ""))
                            for c in meta.get("human_comments", []) if c.get("line")],
            files=meta.get("files", {}),
            opened_at=meta.get("opened_at"),
            first_human_review_at=meta.get("first_human_review_at"),
        ))
    return cases


def match_comments(findings: list[dict], humans: list[HumanComment], window: int = 3) -> list[dict]:
    """Greedy one-to-one matching of human comments to findings by path and line distance."""
    used: set[int] = set()
    matches = []
    for h in humans:
        best, best_d = None, None
        for i, f in enumerate(findings):
            if i in used or f["path"] != h.path:
                continue
            lo, hi = f["line"], f.get("end_line") or f["line"]
            d = 0 if lo <= h.line <= hi else min(abs(h.line - lo), abs(h.line - hi))
            if d <= window and (best_d is None or d < best_d):
                best, best_d = i, d
        if best is not None:
            used.add(best)
            matches.append({"human": f"{h.path}:{h.line}", "finding": f"{findings[best]['path']}:"
                            f"{findings[best]['line']}", "title": findings[best]["title"],
                            "agent": findings[best]["agent"], "distance": best_d})
    return matches


def _hours_between(a: str | None, b: str | None) -> float | None:
    if not a or not b:
        return None
    ta = datetime.fromisoformat(a.replace("Z", "+00:00"))
    tb = datetime.fromisoformat(b.replace("Z", "+00:00"))
    return round((tb - ta).total_seconds() / 3600, 3)


def run_case(case: Case, settings, provider=None, window: int = 3) -> CaseResult:
    from review_pilot.service import review_diff

    t0 = time.perf_counter()
    try:
        result = review_diff(case.diff, settings, title=case.title or case.id, files=case.files or None,
                             provider=provider)
    except Exception as exc:  # a crashing case is a result, not a harness failure
        return CaseResult(case.id, case.source, "error", 0, 0, 0, 0, len(case.human_comments), 0,
                          round(time.perf_counter() - t0, 3),
                          _hours_between(case.opened_at, case.first_human_review_at),
                          error=f"{type(exc).__name__}: {exc}")
    secs = round(time.perf_counter() - t0, 3)
    findings = [f.model_dump(mode="json") for f in result.findings]
    m = result.metrics or {}
    matches = match_comments(findings, case.human_comments, window)
    return CaseResult(
        id=case.id, source=case.source, status=result.status, findings=len(findings),
        candidates=int(m.get("candidates", 0)),
        invalid_before_repair=int(m.get("invalid_before_repair", 0)),
        invalid_after_repair=int(m.get("invalid_after_repair", 0)),
        human_comments=len(case.human_comments), matched_human_comments=len(matches),
        engine_seconds=secs, human_first_review_hours=_hours_between(case.opened_at, case.first_human_review_at),
        matches=matches,
    )


def aggregate(results: list[CaseResult]) -> dict:
    ok = [r for r in results if r.status != "error"]
    cand = sum(r.candidates for r in ok)
    humans = sum(r.human_comments for r in ok)
    human_hours = [r.human_first_review_hours for r in ok if r.human_first_review_hours is not None]
    return {
        "cases": len(results),
        "errors": len(results) - len(ok),
        "candidates": cand,
        "invalid_rate_before_repair": round(sum(r.invalid_before_repair for r in ok) / cand, 4) if cand else None,
        "invalid_rate_after_repair": round(sum(r.invalid_after_repair for r in ok) / cand, 4) if cand else None,
        "human_comments": humans,
        "location_recall": round(sum(r.matched_human_comments for r in ok) / humans, 4) if humans else None,
        "findings_per_pr": round(mean(r.findings for r in ok), 3) if ok else None,
        "engine_seconds_median": round(median(r.engine_seconds for r in ok), 3) if ok else None,
        "human_first_review_hours_median": round(median(human_hours), 3) if human_hours else None,
    }


def _git_sha() -> str | None:
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], cwd=HERE, capture_output=True, text=True,
                              check=True).stdout.strip()
    except Exception:
        return None


CONFIGS = {
    "pipeline": {},
    "no-repair": {"max_repair_attempts": 0},
}


def run(fixtures: Path = DEFAULT_FIXTURES, *, provider_name: str | None = None, model: str | None = None,
        config: str = "pipeline", limit: int | None = None, window: int = 3, provider=None) -> dict:
    from review_pilot import __version__
    from review_pilot.settings import Settings

    overrides = dict(CONFIGS[config])
    if provider_name:
        overrides["llm_provider"] = provider_name
    if model:
        overrides["llm_model"] = model
    settings = Settings.from_env(**overrides)
    cases = load_cases(fixtures)[:limit]
    if not cases:
        raise SystemExit(f"no fixtures found under {fixtures}")
    results = [run_case(c, settings, provider=provider, window=window) for c in cases]
    sources: dict[str, int] = {}
    for c in cases:
        sources[c.source] = sources.get(c.source, 0) + 1
    return {
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "git_sha": _git_sha(),
        "engine_version": __version__,
        "provider": getattr(provider, "name", None) or settings.llm_provider,
        "model": settings.llm_model,
        "config": config,
        "match_window_lines": window,
        "judge": None,
        "corpus": {"cases": len(cases), "sources": sources,
                   "synthetic_only": set(sources) == {"synthetic"}},
        "aggregate": aggregate(results),
        "cases": [asdict(r) for r in results],
    }


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="eval")
    p.add_argument("--fixtures", type=Path, default=DEFAULT_FIXTURES)
    p.add_argument("--out", type=Path, default=DEFAULT_RESULTS)
    p.add_argument("--provider", default=None, help="heuristic | anthropic | openai (default: from env)")
    p.add_argument("--model", default=None)
    p.add_argument("--config", choices=sorted(CONFIGS), default="pipeline")
    p.add_argument("--limit", type=int, default=None)
    p.add_argument("--window", type=int, default=3)
    p.add_argument("--no-write", action="store_true", help="print only; do not write a results file")
    args = p.parse_args(argv)

    report = run(args.fixtures, provider_name=args.provider, model=args.model, config=args.config,
                 limit=args.limit, window=args.window)
    print(json.dumps(report["aggregate"], indent=2))
    if report["corpus"]["synthetic_only"]:
        print("note: synthetic fixtures only; these numbers are a smoke test, not a headline result.",
              file=sys.stderr)
    if not args.no_write:
        args.out.mkdir(parents=True, exist_ok=True)
        stamp = report["created_at"].replace(":", "").replace("-", "")
        path = args.out / f"{stamp}-{report['provider']}-{args.config}.json"
        path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(f"wrote {path}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
