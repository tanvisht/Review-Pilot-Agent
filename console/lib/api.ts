// Thin fetch wrappers. Errors surface the server's message (FastAPI `detail`, gateway `status`).

import { ENGINE_URL, GATEWAY_URL } from "./config";
import type { ConnectedRepo, EngineHealth, JobSummary } from "./types";

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

type Fetch = typeof fetch;

async function request<T>(url: string, init: RequestInit = {}, f: Fetch = fetch): Promise<T> {
  let res: Response;
  try {
    res = await f(url, {
      ...init,
      headers: { Accept: "application/json", ...(init.body ? { "Content-Type": "application/json" } : {}), ...init.headers },
    });
  } catch {
    throw new ApiError(`cannot reach ${new URL(url).origin}; is the service running?`, 0);
  }
  if (res.status === 204) return undefined as T;
  const text = await res.text();
  let body: unknown = null;
  try {
    body = text ? JSON.parse(text) : null;
  } catch {
    body = text;
  }
  if (!res.ok) throw new ApiError(errorMessage(body, res.status), res.status);
  return body as T;
}

export function errorMessage(body: unknown, status: number): string {
  if (body && typeof body === "object") {
    const b = body as Record<string, unknown>;
    if (typeof b.detail === "string") return b.detail;
    if (Array.isArray(b.detail)) {
      return b.detail.map((d) => (d && typeof d === "object" && "msg" in d ? String(d.msg) : String(d))).join("; ");
    }
    if (typeof b.status === "string") return b.status.replace(/_/g, " ");
    if (typeof b.message === "string") return b.message;
  }
  if (typeof body === "string" && body.trim()) return body.trim().slice(0, 200);
  return `request failed (HTTP ${status})`;
}

export interface StartedJob {
  job_id: string;
  events: string;
}

export const engine = {
  health: (f?: Fetch) => request<EngineHealth>(`${ENGINE_URL}/health`, {}, f),
  listReviews: (f?: Fetch) => request<JobSummary[]>(`${ENGINE_URL}/api/reviews`, {}, f),
  getReview: (id: string, f?: Fetch) => request<JobSummary>(`${ENGINE_URL}/api/reviews/${encodeURIComponent(id)}`, {}, f),
  reviewPr: (body: { pr_url: string; post: boolean; github_token?: string }, f?: Fetch) =>
    request<StartedJob>(`${ENGINE_URL}/api/reviews/pr`, { method: "POST", body: JSON.stringify(body) }, f),
  reviewDiff: (body: { diff: string; title: string }, f?: Fetch) =>
    request<StartedJob>(`${ENGINE_URL}/api/reviews/diff`, { method: "POST", body: JSON.stringify(body) }, f),
  eventsUrl: (id: string) => `${ENGINE_URL}/api/reviews/${encodeURIComponent(id)}/events`,
};

export const gateway = {
  listRepos: (f?: Fetch) => request<ConnectedRepo[]>(`${GATEWAY_URL}/api/repos`, {}, f),
  connectRepo: (body: { owner: string; name: string; token?: string; writeEnabled: boolean }, f?: Fetch) =>
    request<ConnectedRepo>(`${GATEWAY_URL}/api/repos`, { method: "POST", body: JSON.stringify(body) }, f),
  disconnectRepo: (id: string, f?: Fetch) =>
    request<void>(`${GATEWAY_URL}/api/repos/${encodeURIComponent(id)}`, { method: "DELETE" }, f),
  webhookUrl: `${GATEWAY_URL}/webhooks/github`,
};
