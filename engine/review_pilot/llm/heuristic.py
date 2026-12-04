"""Deterministic, key-free provider.

Not a replacement for an LLM: it is a fast static-pattern baseline that makes the
whole pipeline runnable offline (CI, demos, eval baselines) and gives the graph
real findings to validate, rank and post.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from review_pilot.crew.specialists import SpecialistTask
from review_pilot.review.triage import is_code, is_test
from review_pilot.schemas.models import InvalidFinding, ReviewPlan


@dataclass(frozen=True)
class Rule:
    pattern: re.Pattern
    severity: str
    confidence: float
    title: str
    rationale: str
    exts: tuple[str, ...] = ()


def R(p, sev, conf, title, why, exts=()):  # noqa: N802 - tiny DSL
    return Rule(re.compile(p), sev, conf, title, why, exts)


PY = (".py",)
JS = (".js", ".jsx", ".ts", ".tsx")

RULES: dict[str, list[Rule]] = {
    "security": [
        R(r"\b(eval|exec)\s*\(", "blocker", 0.85, "Dynamic code execution",
          "eval/exec on data that can be influenced by callers allows arbitrary code execution."),
        R(r"""\.execute\(\s*f["']|\.execute\(\s*["'][^"']*["']\s*(%|\+)|\.execute\([^)]*\.format\(""",
          "blocker", 0.9, "SQL built from string interpolation",
          "Interpolating values into SQL text enables SQL injection; pass parameters separately "
          "so the driver escapes them."),
        R(r"\bpickle\.loads?\(", "major", 0.8, "Unsafe deserialization with pickle",
          "pickle can execute arbitrary code while loading; never unpickle data that crosses a trust "
          "boundary. Use JSON or a signed format.", PY),
        R(r"yaml\.load\((?![^)]*SafeLoader)", "major", 0.8, "yaml.load without SafeLoader",
          "yaml.load with the default loader can construct arbitrary Python objects; use yaml.safe_load.", PY),
        R(r"shell\s*=\s*True", "major", 0.75, "subprocess with shell=True",
          "shell=True passes the command through the shell, so any interpolated value can inject commands."),
        R(r"verify\s*=\s*False", "major", 0.8, "TLS certificate verification disabled",
          "verify=False accepts any certificate and exposes the connection to man-in-the-middle attacks."),
        R(r"""(?i)\b(api[_-]?key|secret|password|passwd|token|access[_-]?key)\b\s*[:=]\s*["'][^"'\s]{8,}["']""",
          "blocker", 0.9, "Hardcoded credential",
          "A credential committed to source control must be considered leaked; load it from the "
          "environment or a secret manager and rotate this value."),
        R(r"\.innerHTML\s*=", "major", 0.7, "Assignment to innerHTML",
          "Assigning untrusted strings to innerHTML enables XSS; use textContent or a sanitizer.", JS),
    ],
    "correctness": [
        R(r"^\s*except\s*:\s*$", "major", 0.85, "Bare except swallows all errors",
          "A bare except also catches KeyboardInterrupt/SystemExit and hides real failures; catch the "
          "specific exceptions you expect.", PY),
        R(r"^\s*except\s+Exception\s*:\s*pass\b", "major", 0.8, "Exception silently ignored",
          "Swallowing every exception makes failures invisible; log or re-raise.", PY),
        R(r"def\s+\w+\([^)]*=\s*(\[\]|\{\}|set\(\))", "major", 0.85, "Mutable default argument",
          "Default values are evaluated once, so the same list/dict is shared across calls.", PY),
        R(r"[!=]=\s*None\b", "minor", 0.6, "Comparison to None with == / !=",
          "Use `is None` / `is not None`; == can be overridden and is slower.", PY),
        R(r"(?<![=!<>])==(?!=)\s*(null|undefined)\b", "minor", 0.5, "Loose equality with null",
          "Loose equality conflates null and undefined; use === unless that is intended.", JS),
    ],
    "performance": [
        R(r"\b(time\.sleep)\(", "minor", 0.5, "Blocking sleep",
          "time.sleep blocks the worker thread; in async or request paths this stalls throughput.", PY),
    ],
    "maintainability": [
        R(r"\b(TODO|FIXME|XXX)\b", "nit", 0.6, "TODO left in code",
          "Unticketed TODOs tend to outlive their context; link an issue or resolve it before merge."),
        R(r"^\s*print\(", "nit", 0.55, "Debug print statement",
          "Use the logging module so output can be levelled and routed instead of print.", PY),
        R(r"console\.log\(", "nit", 0.55, "console.log left in code",
          "Remove debug logging or route it through the project logger.", JS),
        R(r"^\s*DEBUG\s*=\s*True\b", "major", 0.7, "DEBUG enabled in committed config",
          "Shipping DEBUG=True can expose stack traces and internals in production; read it from env."),
    ],
}

LOOP_RE = re.compile(r"^(\s*)(for|while)\b")
IO_IN_LOOP_RE = re.compile(r"\.(execute|query|get|post|fetch|find|filter|all)\(|requests\.|fetch\(|await ")
DEF_RE = re.compile(r"^\s*(?:async\s+)?def\s+([a-zA-Z]\w*)|^\s*(?:export\s+)?(?:async\s+)?function\s+(\w+)"
                    r"|^\s*public\s+[\w<>\[\]]+\s+(\w+)\s*\(")


def _ext_ok(rule: Rule, path: str) -> bool:
    return not rule.exts or path.endswith(rule.exts)


class HeuristicProvider:
    name = "heuristic"

    def review(self, task: SpecialistTask) -> list[dict]:
        out: list[dict] = []
        for fd in task.files:
            if not is_code(fd.path) and not fd.path.endswith((".env", ".cfg", ".ini", ".yml", ".yaml")):
                continue
            added = fd.added_lines
            for rule in RULES.get(task.agent, []):
                if not _ext_ok(rule, fd.path):
                    continue
                for ln, text in sorted(added.items()):
                    if rule.pattern.search(text):
                        out.append(self._f(task.agent, fd.path, ln, rule.severity, rule.confidence,
                                           rule.title, rule.rationale))
            if task.agent == "performance":
                out += self._io_in_loop(fd)
        if task.agent == "tests":
            out += self._missing_tests(task)
        return out

    def repair(self, task: SpecialistTask, invalid: list[InvalidFinding]) -> list[dict]:
        return []  # rules anchor to added lines, so nothing to repair

    def refine_plan(self, plan: ReviewPlan, task_summary: str) -> ReviewPlan:
        return plan

    @staticmethod
    def _f(agent, path, line, sev, conf, title, why) -> dict:
        return {"agent": agent, "path": path, "line": line, "severity": sev, "confidence": conf,
                "title": title, "rationale": why}

    def _io_in_loop(self, fd) -> list[dict]:
        out = []
        for h in fd.hunks:
            loop_indent: int | None = None
            for ln in h.lines:
                if ln.new_lineno is None:
                    continue
                text = ln.content
                indent = len(text) - len(text.lstrip())
                m = LOOP_RE.match(text)
                if m:
                    loop_indent = len(m.group(1))
                    continue
                if loop_indent is not None and text.strip() and indent <= loop_indent:
                    loop_indent = None
                if loop_indent is not None and ln.kind == "+" and IO_IN_LOOP_RE.search(text):
                    out.append(self._f("performance", fd.path, ln.new_lineno, "major", 0.7,
                                       "Query or network call inside a loop",
                                       "One round-trip per iteration (N+1) scales linearly with input size; "
                                       "batch the call (e.g. WHERE id IN (...)) outside the loop."))
        return out

    def _missing_tests(self, task: SpecialistTask) -> list[dict]:
        all_paths = [f.path for f in task.files] + task.other_paths
        if any(is_test(p) for p in all_paths):
            return []
        for fd in task.files:
            if not is_code(fd.path) or is_test(fd.path):
                continue
            for ln, text in sorted(fd.added_lines.items()):
                m = DEF_RE.match(text)
                if m:
                    name = next(g for g in m.groups() if g)
                    if name.startswith("_"):
                        continue
                    return [self._f("tests", fd.path, ln, "minor", 0.6, f"No tests for new `{name}`",
                                    "This PR adds or changes public behaviour but touches no test files; add a "
                                    "test that pins the new behaviour and its edge cases.")]
        return []
