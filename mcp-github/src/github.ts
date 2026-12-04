/**
 * Minimal GitHub REST client for the pull-request tools.
 *
 * - `fetch` and `sleep` are injectable so the client is fully testable offline.
 * - Primary/secondary rate limits: if GitHub says to wait (Retry-After or
 *   x-ratelimit-reset) and the wait is short, we sleep and retry once;
 *   otherwise we throw a RateLimitError carrying `retryAfter` seconds.
 * - Pagination follows the RFC 5988 `Link: <...>; rel="next"` header.
 */

export type FetchLike = (input: string, init?: RequestInit) => Promise<Response>;

export interface GitHubClientOptions {
  token?: string;
  baseUrl?: string;
  fetch?: FetchLike;
  sleep?: (ms: number) => Promise<void>;
  /** Longest rate-limit wait (seconds) we are willing to sleep through. */
  maxRateLimitWait?: number;
  now?: () => number;
  userAgent?: string;
}

export class GitHubError extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message);
    this.name = "GitHubError";
  }
}

export class RateLimitError extends GitHubError {
  constructor(
    message: string,
    status: number,
    readonly retryAfter: number,
  ) {
    super(message, status);
    this.name = "RateLimitError";
  }
}

export interface PullRequestSummary {
  number: number;
  title: string;
  body: string;
  author: string;
  state: string;
  draft: boolean;
  base_ref: string;
  head_ref: string;
  base_sha: string;
  head_sha: string;
  html_url: string;
  additions: number;
  deletions: number;
  changed_files: number;
}

export interface ChangedFile {
  filename: string;
  status: string;
  additions: number;
  deletions: number;
  changes: number;
  previous_filename?: string;
}

export interface ReviewCommentInput {
  path: string;
  line: number;
  side?: "RIGHT" | "LEFT";
  start_line?: number;
  start_side?: "RIGHT" | "LEFT";
  body: string;
}

export interface CreateReviewInput {
  commit_id: string;
  body: string;
  event: "COMMENT" | "REQUEST_CHANGES" | "APPROVE";
  comments: ReviewCommentInput[];
}

const defaultSleep = (ms: number) => new Promise<void>((r) => setTimeout(r, ms));

export function parseNextLink(link: string | null): string | null {
  if (!link) return null;
  for (const part of link.split(",")) {
    const m = part.match(/<([^>]+)>\s*;\s*rel="?next"?/);
    if (m) return m[1];
  }
  return null;
}

/** Seconds to wait before retrying, or null if the response is not a rate-limit response. */
export function rateLimitWait(res: Response, nowMs: number): number | null {
  if (res.status !== 403 && res.status !== 429) return null;
  const retryAfter = res.headers.get("retry-after");
  if (retryAfter && /^\d+$/.test(retryAfter.trim())) return Number(retryAfter.trim());
  if (res.headers.get("x-ratelimit-remaining") === "0") {
    const reset = Number(res.headers.get("x-ratelimit-reset"));
    if (Number.isFinite(reset) && reset > 0) return Math.max(0, Math.ceil(reset - nowMs / 1000));
    return 60;
  }
  return res.status === 429 ? 60 : null;
}

export class GitHubClient {
  private readonly baseUrl: string;
  private readonly fetchImpl: FetchLike;
  private readonly sleep: (ms: number) => Promise<void>;
  private readonly maxWait: number;
  private readonly now: () => number;

  constructor(private readonly opts: GitHubClientOptions = {}) {
    this.baseUrl = (opts.baseUrl ?? "https://api.github.com").replace(/\/+$/, "");
    this.fetchImpl = opts.fetch ?? ((input, init) => fetch(input, init));
    this.sleep = opts.sleep ?? defaultSleep;
    this.maxWait = opts.maxRateLimitWait ?? 30;
    this.now = opts.now ?? Date.now;
  }

  private headers(accept: string, extra?: Record<string, string>): Record<string, string> {
    const h: Record<string, string> = {
      Accept: accept,
      "User-Agent": this.opts.userAgent ?? "review-pilot-mcp-github",
      "X-GitHub-Api-Version": "2022-11-28",
      ...extra,
    };
    if (this.opts.token) h.Authorization = `Bearer ${this.opts.token}`;
    return h;
  }

  async request(
    path: string,
    init: { method?: string; accept?: string; body?: unknown } = {},
  ): Promise<Response> {
    const url = path.startsWith("http") ? path : `${this.baseUrl}${path}`;
    const reqInit: RequestInit = {
      method: init.method ?? "GET",
      headers: this.headers(
        init.accept ?? "application/vnd.github+json",
        init.body !== undefined ? { "Content-Type": "application/json" } : undefined,
      ),
      body: init.body !== undefined ? JSON.stringify(init.body) : undefined,
    };
    for (let attempt = 0; ; attempt++) {
      const res = await this.fetchImpl(url, reqInit);
      if (res.ok) return res;
      const wait = rateLimitWait(res, this.now());
      if (wait !== null) {
        if (attempt === 0 && wait <= this.maxWait) {
          await this.sleep(wait * 1000);
          continue;
        }
        throw new RateLimitError(`GitHub rate limit hit; retry after ${wait}s`, res.status, wait);
      }
      let detail = "";
      try {
        const data = (await res.json()) as { message?: string };
        detail = data?.message ?? "";
      } catch {
        /* non-JSON error body */
      }
      throw new GitHubError(`GitHub ${res.status} for ${reqInit.method} ${path}${detail ? `: ${detail}` : ""}`, res.status);
    }
  }

  private static repoPath(owner: string, repo: string): string {
    return `/repos/${encodeURIComponent(owner)}/${encodeURIComponent(repo)}`;
  }

  async getPullRequest(owner: string, repo: string, n: number): Promise<PullRequestSummary> {
    const d = (await (await this.request(`${GitHubClient.repoPath(owner, repo)}/pulls/${n}`)).json()) as any;
    return {
      number: d.number,
      title: d.title ?? "",
      body: d.body ?? "",
      author: d.user?.login ?? "",
      state: d.state ?? "",
      draft: Boolean(d.draft),
      base_ref: d.base?.ref ?? "",
      head_ref: d.head?.ref ?? "",
      base_sha: d.base?.sha ?? "",
      head_sha: d.head?.sha ?? "",
      html_url: d.html_url ?? "",
      additions: d.additions ?? 0,
      deletions: d.deletions ?? 0,
      changed_files: d.changed_files ?? 0,
    };
  }

  async getPullRequestDiff(owner: string, repo: string, n: number): Promise<string> {
    const res = await this.request(`${GitHubClient.repoPath(owner, repo)}/pulls/${n}`, {
      accept: "application/vnd.github.v3.diff",
    });
    return res.text();
  }

  async listChangedFiles(owner: string, repo: string, n: number, maxPages = 30): Promise<ChangedFile[]> {
    const out: ChangedFile[] = [];
    let next: string | null = `${GitHubClient.repoPath(owner, repo)}/pulls/${n}/files?per_page=100`;
    for (let page = 0; next && page < maxPages; page++) {
      const res = await this.request(next);
      const items = (await res.json()) as any[];
      for (const f of items) {
        out.push({
          filename: f.filename,
          status: f.status,
          additions: f.additions ?? 0,
          deletions: f.deletions ?? 0,
          changes: f.changes ?? 0,
          ...(f.previous_filename ? { previous_filename: f.previous_filename } : {}),
        });
      }
      next = parseNextLink(res.headers.get("link"));
    }
    return out;
  }

  async getFileContents(owner: string, repo: string, path: string, ref?: string): Promise<string> {
    const enc = path.split("/").map(encodeURIComponent).join("/");
    const q = ref ? `?ref=${encodeURIComponent(ref)}` : "";
    const res = await this.request(`${GitHubClient.repoPath(owner, repo)}/contents/${enc}${q}`, {
      accept: "application/vnd.github.raw+json",
    });
    return res.text();
  }

  async searchCode(owner: string, repo: string, query: string, limit = 20): Promise<{ path: string; url: string }[]> {
    const q = encodeURIComponent(`${query} repo:${owner}/${repo}`);
    const res = await this.request(`/search/code?q=${q}&per_page=${Math.min(Math.max(limit, 1), 100)}`);
    const d = (await res.json()) as { items?: any[] };
    return (d.items ?? []).slice(0, limit).map((i) => ({ path: i.path, url: i.html_url }));
  }

  async createReview(owner: string, repo: string, n: number, input: CreateReviewInput): Promise<{ id: number; html_url: string }> {
    const res = await this.request(`${GitHubClient.repoPath(owner, repo)}/pulls/${n}/reviews`, {
      method: "POST",
      body: input,
    });
    const d = (await res.json()) as any;
    return { id: d.id, html_url: d.html_url ?? "" };
  }
}
