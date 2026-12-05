import { describe, expect, it } from "vitest";
import { applyEvent, initialPipeline, parseEvent, progress, type PipelineState } from "@/lib/pipeline";
import type { EngineEvent, ReviewResult } from "@/lib/types";

function run(events: EngineEvent[], start: PipelineState = initialPipeline()): PipelineState {
  return events.reduce(applyEvent, start);
}

const result: ReviewResult = {
  pr: { ref: { owner: "local", repo: "diff", number: 1 }, title: "t", body: "", author: "", base_sha: "", head_sha: "local" },
  status: "dry_run",
  verdict: "COMMENT",
  summary: "1 finding",
  findings: [],
  dropped: [],
  partial: false,
  metrics: {},
};

describe("pipeline reducer", () => {
  it("starts with every graph node pending", () => {
    const s = initialPipeline();
    expect(s.status).toBe("idle");
    expect(Object.values(s.nodes).every((n) => n.status === "pending")).toBe(true);
    expect(Object.keys(s.nodes)).toContain("crew_review");
  });

  it("lights nodes up start -> end and records timing and info", () => {
    const s = run([
      { seq: 0, ts: 1, type: "status", status: "running" },
      { seq: 1, ts: 1, type: "node", node: "fetch_pr", status: "start" },
      { seq: 2, ts: 2, type: "node", node: "fetch_pr", status: "end", ms: 41, info: { title: "Fix it" } },
      { seq: 3, ts: 2, type: "node", node: "triage", status: "start" },
    ]);
    expect(s.status).toBe("running");
    expect(s.nodes.fetch_pr).toMatchObject({ status: "done", ms: 41, runs: 1, info: { title: "Fix it" } });
    expect(s.nodes.triage.status).toBe("running");
    expect(progress(s)).toEqual({ done: 1, total: 10 });
  });

  it("accumulates runs and time for the validate/repair loop", () => {
    const s = run([
      { seq: 0, ts: 0, type: "node", node: "validate", status: "start" },
      { seq: 1, ts: 0, type: "node", node: "validate", status: "end", ms: 5 },
      { seq: 2, ts: 0, type: "node", node: "repair", status: "start" },
      { seq: 3, ts: 0, type: "node", node: "repair", status: "end", ms: 20 },
      { seq: 4, ts: 0, type: "node", node: "validate", status: "start" },
      { seq: 5, ts: 0, type: "node", node: "validate", status: "end", ms: 7 },
    ]);
    expect(s.nodes.validate).toMatchObject({ runs: 2, ms: 12, status: "done" });
    expect(s.nodes.repair.runs).toBe(1);
  });

  it("ignores replayed events (the engine resends its backlog on reconnect)", () => {
    const evs: EngineEvent[] = [
      { seq: 0, ts: 0, type: "node", node: "validate", status: "start" },
      { seq: 1, ts: 0, type: "node", node: "validate", status: "end", ms: 5 },
    ];
    const once = run(evs);
    const twice = run(evs, once);
    expect(twice).toBe(once);
    expect(twice.nodes.validate).toMatchObject({ runs: 1, ms: 5 });
  });

  it("marks never-started nodes skipped on done and keeps the result", () => {
    const s = run([
      { seq: 0, ts: 0, type: "node", node: "fetch_pr", status: "start" },
      { seq: 1, ts: 0, type: "node", node: "fetch_pr", status: "end", ms: 1 },
      { seq: 2, ts: 0, type: "result", result },
      { seq: 3, ts: 0, type: "status", status: "done" },
    ]);
    expect(s.status).toBe("done");
    expect(s.result?.summary).toBe("1 finding");
    expect(s.nodes.repair.status).toBe("skipped");
    expect(s.nodes.fetch_pr.status).toBe("done");
    expect(progress(s).done).toBe(10);
  });

  it("surfaces node errors and failure status", () => {
    const s = run([
      { seq: 0, ts: 0, type: "node", node: "fetch_pr", status: "start" },
      { seq: 1, ts: 0, type: "node", node: "fetch_pr", status: "error", error: "404 Not Found" },
      { seq: 2, ts: 0, type: "status", status: "failed", error: "HTTPError: 404" },
    ]);
    expect(s.nodes.fetch_pr).toMatchObject({ status: "error", error: "404 Not Found" });
    expect(s.status).toBe("failed");
    expect(s.error).toBe("HTTPError: 404");
    expect(s.nodes.triage.status).toBe("skipped");
  });

  it("marks a node still running at failure as errored", () => {
    const s = run([
      { seq: 0, ts: 0, type: "node", node: "crew_review", status: "start" },
      { seq: 1, ts: 0, type: "status", status: "failed" },
    ]);
    expect(s.nodes.crew_review.status).toBe("error");
    expect(s.error).toBe("review failed");
  });

  it("collects repair warnings", () => {
    const s = run([{ seq: 0, ts: 0, type: "warning", node: "repair", agent: "security", error: "timeout" }]);
    expect(s.warnings).toEqual(["repair: security: timeout"]);
  });
});

describe("parseEvent", () => {
  it("parses known event types", () => {
    expect(parseEvent('{"seq":1,"ts":0,"type":"node","node":"plan","status":"start"}')).toMatchObject({ node: "plan" });
  });
  it("rejects unknown or malformed payloads", () => {
    expect(parseEvent("not json")).toBeNull();
    expect(parseEvent('{"type":"mystery"}')).toBeNull();
    expect(parseEvent("null")).toBeNull();
  });
});
