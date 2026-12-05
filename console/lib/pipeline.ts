// Pure reducer: engine SSE events -> what the review page renders.
// The engine replays its whole backlog on every (re)connect, so events are de-duplicated by seq.

import type { EngineEvent, JobStatus, ReviewResult } from "./types";

export const GRAPH_NODES = [
  { id: "fetch_pr", label: "Fetch PR", detail: "diff, metadata, head SHA via MCP" },
  { id: "triage", label: "Triage", detail: "skip generated / vendored / oversized" },
  { id: "plan", label: "Plan", detail: "choose specialists per file" },
  { id: "retrieve_context", label: "Retrieve context", detail: "symbols from the diff, BM25 / LlamaIndex" },
  { id: "crew_review", label: "Crew review", detail: "CrewAI specialists in parallel" },
  { id: "validate", label: "Validate", detail: "schema + diff-anchored line check" },
  { id: "repair", label: "Repair", detail: "bounded re-ask for invalid findings" },
  { id: "aggregate", label: "Aggregate", detail: "dedupe, rank, comment budget" },
  { id: "human_gate", label: "Human gate", detail: "optional approval for blockers" },
  { id: "post_review", label: "Post review", detail: "one review, inline comments" },
] as const;

export type NodeId = (typeof GRAPH_NODES)[number]["id"];
export type NodeStatus = "pending" | "running" | "done" | "error" | "skipped";

export interface NodeView {
  id: string;
  status: NodeStatus;
  runs: number;
  ms: number;
  info: Record<string, unknown> | null;
  error: string | null;
}

export interface PipelineState {
  status: JobStatus | "idle";
  nodes: Record<string, NodeView>;
  warnings: string[];
  result: ReviewResult | null;
  error: string | null;
  seen: number[];
}

export function initialPipeline(): PipelineState {
  const nodes: Record<string, NodeView> = {};
  for (const n of GRAPH_NODES) nodes[n.id] = { id: n.id, status: "pending", runs: 0, ms: 0, info: null, error: null };
  return { status: "idle", nodes, warnings: [], result: null, error: null, seen: [] };
}

export function isTerminal(status: PipelineState["status"]): boolean {
  return status === "done" || status === "failed";
}

function node(state: PipelineState, id: string): NodeView {
  return state.nodes[id] ?? { id, status: "pending", runs: 0, ms: 0, info: null, error: null };
}

export function applyEvent(state: PipelineState, ev: EngineEvent): PipelineState {
  if (typeof ev.seq === "number" && state.seen.includes(ev.seq)) return state;
  const next: PipelineState = {
    ...state,
    nodes: { ...state.nodes },
    seen: typeof ev.seq === "number" ? [...state.seen, ev.seq] : state.seen,
  };

  switch (ev.type) {
    case "status": {
      next.status = ev.status;
      if (ev.status === "failed") next.error = ev.error ?? "review failed";
      if (isTerminal(ev.status)) {
        // Anything that never started was routed around by the graph (e.g. no repair needed, dry run).
        for (const [id, n] of Object.entries(next.nodes)) {
          if (n.status === "pending") next.nodes[id] = { ...n, status: "skipped" };
          if (n.status === "running" && ev.status === "failed") next.nodes[id] = { ...n, status: "error" };
        }
      }
      return next;
    }
    case "node": {
      const n = node(next, ev.node);
      if (ev.status === "start") {
        next.nodes[ev.node] = { ...n, status: "running", runs: n.runs + 1, error: null };
        if (next.status === "idle" || next.status === "queued") next.status = "running";
      } else if (ev.status === "end") {
        next.nodes[ev.node] = { ...n, status: "done", ms: n.ms + (ev.ms ?? 0), info: ev.info ?? null };
      } else {
        next.nodes[ev.node] = { ...n, status: "error", error: ev.error ?? "node failed" };
      }
      return next;
    }
    case "warning":
      next.warnings = [...next.warnings, [ev.node, ev.agent, ev.error].filter(Boolean).join(": ")];
      return next;
    case "result":
      next.result = ev.result;
      return next;
    default:
      return state;
  }
}

/** Parses one SSE `data:` payload; returns null for anything that is not a known engine event. */
export function parseEvent(data: string): EngineEvent | null {
  try {
    const ev = JSON.parse(data);
    if (ev && typeof ev === "object" && ["status", "node", "warning", "result"].includes(ev.type)) return ev;
  } catch {
    /* keep-alives and malformed frames are ignored */
  }
  return null;
}

export function progress(state: PipelineState): { done: number; total: number } {
  const all = Object.values(state.nodes);
  return { done: all.filter((n) => n.status !== "pending" && n.status !== "running").length, total: all.length };
}
