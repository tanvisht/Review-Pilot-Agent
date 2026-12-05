import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { FindingsView } from "@/components/FindingsView";
import { PipelineView } from "@/components/PipelineView";
import { indexDiff } from "@/lib/diff";
import { applyEvent, initialPipeline } from "@/lib/pipeline";
import { SAMPLE_DIFF } from "@/lib/sample";
import type { EngineEvent, Finding, ReviewResult } from "@/lib/types";

afterEach(cleanup);

const finding = (over: Partial<Finding>): Finding => ({
  agent: "security",
  path: "api/orders.py",
  line: 38,
  severity: "blocker",
  confidence: 0.9,
  title: "SQL built from request input",
  rationale: "customer is interpolated into the statement.",
  ...over,
});

const result = (findings: Finding[]): ReviewResult => ({
  pr: { ref: { owner: "local", repo: "diff", number: 1 }, title: "Sample", body: "", author: "", base_sha: "", head_sha: "local" },
  status: "dry_run",
  verdict: "REQUEST_CHANGES",
  summary: "Two findings.",
  findings,
  dropped: [],
  partial: false,
  metrics: {},
});

describe("PipelineView", () => {
  it("renders every node with its live status", () => {
    const events: EngineEvent[] = [
      { seq: 0, ts: 0, type: "node", node: "fetch_pr", status: "start" },
      { seq: 1, ts: 0, type: "node", node: "fetch_pr", status: "end", ms: 12, info: { title: "Fix", head_sha: "abc1234" } },
      { seq: 2, ts: 0, type: "node", node: "triage", status: "start" },
    ];
    const state = events.reduce(applyEvent, initialPipeline());
    const { container } = render(<PipelineView state={state} />);
    const steps = container.querySelectorAll("li.step");
    expect(steps).toHaveLength(10);
    const fetch = container.querySelector('[data-node="fetch_pr"]')!;
    expect(fetch.getAttribute("data-status")).toBe("done");
    expect(fetch.textContent).toContain("12 ms");
    expect(fetch.textContent).toContain("head_sha=abc1234");
    expect(container.querySelector('[data-node="triage"]')!.getAttribute("data-status")).toBe("running");
    expect(screen.getByText("1/10")).toBeTruthy();
  });

  it("can hide timings (used by the illustrative mockup)", () => {
    const state = [
      { seq: 0, ts: 0, type: "node", node: "plan", status: "end", ms: 5 } as EngineEvent,
    ].reduce(applyEvent, initialPipeline());
    const { container } = render(<PipelineView state={state} showTiming={false} />);
    expect(container.querySelector('[data-node="plan"]')!.textContent).not.toContain("ms");
  });
});

describe("FindingsView", () => {
  const findings = [
    finding({}),
    finding({ path: "api/orders.py", line: 46, end_line: 47, severity: "major", agent: "correctness", title: "Bare except swallows errors", suggestion: "except Exception:\n    log.exception('restore failed')" }),
    finding({ path: "README.md", line: 3, severity: "nit", agent: "maintainability", title: "Typo in heading" }),
  ];

  it("groups by file with counts, worst file first", () => {
    render(<FindingsView result={result(findings)} />);
    const files = screen.getAllByRole("region");
    expect(files.map((f) => f.getAttribute("aria-label"))).toEqual(["api/orders.py", "README.md"]);
    expect(within(files[0]).getAllByRole("article")).toHaveLength(2);
    expect(screen.getByText("suggested change")).toBeTruthy();
    expect(screen.getByText(/verdict REQUEST_CHANGES/)).toBeTruthy();
  });

  it("filters by severity when a counter is toggled", () => {
    render(<FindingsView result={result(findings)} />);
    fireEvent.click(screen.getByRole("button", { name: /nit/ }));
    expect(screen.queryByText("Typo in heading")).toBeNull();
    expect(screen.getAllByRole("region")).toHaveLength(1);
  });

  it("filters by agent", () => {
    render(<FindingsView result={result(findings)} />);
    fireEvent.change(screen.getByRole("combobox"), { target: { value: "security" } });
    expect(screen.getAllByRole("article")).toHaveLength(1);
  });

  it("shows the diff lines a finding points at", () => {
    render(<FindingsView result={result([finding({ line: 38, end_line: 39 })])} diff={indexDiff(SAMPLE_DIFF)} />);
    const diff = screen.getByLabelText("diff around api/orders.py:38");
    expect(diff.textContent).toContain('sql = f"SELECT * FROM orders');
    expect(diff.querySelectorAll(".diff-hit")).toHaveLength(2);
  });

  it("explains an empty result", () => {
    render(<FindingsView result={result([])} />);
    expect(screen.getByText("No findings survived validation.")).toBeTruthy();
  });
});
