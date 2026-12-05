// Mirrors engine/review_pilot/schemas/models.py and api/app.py. Keep in sync with the engine.

export type Severity = "blocker" | "major" | "minor" | "nit";
export type AgentName = "correctness" | "security" | "performance" | "tests" | "maintainability";

export interface Finding {
  agent: AgentName;
  path: string;
  line: number;
  end_line?: number | null;
  severity: Severity;
  confidence: number;
  title: string;
  rationale: string;
  suggestion?: string | null;
  references?: string[];
}

export interface InvalidFinding {
  raw: Record<string, unknown>;
  errors: string[];
  stage: "structural" | "semantic";
}

export interface PullRequestRef {
  owner: string;
  repo: string;
  number: number;
}

export interface ReviewResult {
  pr: { ref: PullRequestRef; title: string; body: string; author: string; base_sha: string; head_sha: string };
  status: "posted" | "dry_run" | "skipped" | "awaiting_human" | "rejected" | "stale";
  verdict: "COMMENT" | "REQUEST_CHANGES";
  summary: string;
  findings: Finding[];
  dropped: InvalidFinding[];
  skipped_reason?: string | null;
  partial: boolean;
  metrics: Record<string, number>;
}

export type JobStatus = "queued" | "running" | "done" | "failed";

export interface JobSummary {
  id: string;
  kind: "pr" | "diff" | string;
  target: string;
  status: JobStatus;
  created_at: number;
  finished_at: number | null;
  error: string | null;
  result: ReviewResult | null;
  events: number;
}

export interface EngineHealth {
  status: string;
  version: string;
  provider: string;
  write_enabled: boolean;
  scm: "mcp" | "rest" | string;
}

/** Events published by the engine (graph/builder.py, service.py, api/app.py). */
export type EngineEvent =
  | { seq: number; ts: number; type: "status"; status: JobStatus; error?: string | null }
  | {
      seq: number;
      ts: number;
      type: "node";
      node: string;
      status: "start" | "end" | "error";
      ms?: number;
      info?: Record<string, unknown> | null;
      error?: string;
    }
  | { seq: number; ts: number; type: "warning"; node?: string; agent?: string; error?: string }
  | { seq: number; ts: number; type: "result"; result: ReviewResult };

/** Gateway (Java) repo registry: gateway/src/main/java/.../repo/Repository.java */
export interface ConnectedRepo {
  id: string;
  owner: string;
  name: string;
  writeEnabled: boolean;
  createdAt: string;
  hasToken: boolean;
}
