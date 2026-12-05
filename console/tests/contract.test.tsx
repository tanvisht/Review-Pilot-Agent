// Contract test against a stream recorded from the real engine (console/scripts/record_engine_events.py):
// if the engine's event or result shapes drift, this is where the console finds out.

import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { FindingsView } from "@/components/FindingsView";
import { indexDiff } from "@/lib/diff";
import { applyEvent, initialPipeline, parseEvent } from "@/lib/pipeline";
import { SAMPLE_DIFF } from "@/lib/sample";
import recorded from "./fixtures/engine-events.sample.json";

afterEach(cleanup);

// Round-trip through the same parser the EventSource handler uses.
const events = (recorded as unknown[]).map((e) => parseEvent(JSON.stringify(e)));

describe("recorded engine stream (sample diff, heuristic provider)", () => {
  it("contains only events the console understands", () => {
    expect(events.every((e) => e !== null)).toBe(true);
  });

  it("drives the pipeline to done with a result", () => {
    const state = events.reduce((s, e) => applyEvent(s, e!), initialPipeline());
    expect(state.status).toBe("done");
    expect(state.error).toBeNull();
    expect(state.result).not.toBeNull();
    for (const node of ["fetch_pr", "triage", "plan", "retrieve_context", "crew_review", "validate", "aggregate"]) {
      expect(state.nodes[node].status, node).toBe("done");
    }
    // dry run: nothing posted, so the graph ends after aggregate
    expect(state.nodes.post_review.status).toBe("skipped");
    expect(state.result!.status).toBe("dry_run");
  });

  it("anchors every finding to a line of the sample diff and renders it inline", () => {
    const state = events.reduce((s, e) => applyEvent(s, e!), initialPipeline());
    const findings = state.result!.findings;
    expect(findings.length).toBeGreaterThan(0);
    const idx = indexDiff(SAMPLE_DIFF);
    const newLines = new Set(idx.get("api/orders.py")!.map((l) => l.newLine));
    for (const f of findings) expect(newLines.has(f.line), `${f.path}:${f.line}`).toBe(true);

    render(<FindingsView result={state.result!} diff={idx} />);
    expect(screen.getAllByRole("article")).toHaveLength(findings.length);
    expect(screen.getAllByLabelText(/^diff around api\/orders\.py:/)).toHaveLength(findings.length);
  });
});
