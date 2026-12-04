/**
 * Tool handlers. Each handler is a plain async function `(client, args) -> ToolResult`
 * so it can be unit-tested without an MCP transport.
 */
import { z } from "zod";

import { GitHubClient, GitHubError, RateLimitError } from "./github.js";

export interface ToolResult {
  [key: string]: unknown;
  content: { type: "text"; text: string }[];
  isError?: boolean;
}

export interface ToolContext {
  client: GitHubClient;
  allowWrite: boolean;
}

const owner = z.string().min(1).regex(/^[\w.-]+$/, "invalid owner");
const repo = z.string().min(1).regex(/^[\w.-]+$/, "invalid repo");
const pullNumber = z.number().int().positive();

export const schemas = {
  get_pull_request: { owner, repo, pull_number: pullNumber },
  get_pull_request_diff: { owner, repo, pull_number: pullNumber },
  list_changed_files: { owner, repo, pull_number: pullNumber },
  get_file_contents: {
    owner,
    repo,
    path: z.string().min(1).refine((p) => !p.split("/").includes(".."), "path traversal is not allowed"),
    ref: z.string().min(1).optional(),
  },
  search_code: { owner, repo, query: z.string().min(1).max(256), limit: z.number().int().min(1).max(100).optional() },
  create_pull_request_review: {
    owner,
    repo,
    pull_number: pullNumber,
    commit_id: z.string().min(7),
    body: z.string(),
    event: z.enum(["COMMENT", "REQUEST_CHANGES"]).default("COMMENT"),
    comments: z
      .array(
        z.object({
          path: z.string().min(1),
          line: z.number().int().positive(),
          side: z.enum(["RIGHT", "LEFT"]).optional(),
          start_line: z.number().int().positive().optional(),
          start_side: z.enum(["RIGHT", "LEFT"]).optional(),
          body: z.string().min(1),
        }),
      )
      .max(50)
      .default([]),
  },
} as const;

export const descriptions: Record<keyof typeof schemas, string> = {
  get_pull_request: "Pull request metadata: title, body, author, base/head refs and SHAs.",
  get_pull_request_diff: "The pull request as a unified diff.",
  list_changed_files: "Files changed in the pull request with status and line counts (all pages).",
  get_file_contents: "Raw contents of a file at a ref (branch, tag or SHA).",
  search_code: "Code search scoped to the given repository.",
  create_pull_request_review:
    "WRITE: post a review with inline comments. Disabled unless REVIEW_PILOT_ALLOW_WRITE=1. " +
    "Refuses to post if commit_id is no longer the PR head (stale review).",
};

const text = (t: string): ToolResult => ({ content: [{ type: "text", text: t }] });
const json = (v: unknown): ToolResult => text(JSON.stringify(v, null, 2));
const error = (t: string): ToolResult => ({ content: [{ type: "text", text: t }], isError: true });

type Args<K extends keyof typeof schemas> = z.infer<z.ZodObject<(typeof schemas)[K]>>;

export async function guard(fn: () => Promise<ToolResult>): Promise<ToolResult> {
  try {
    return await fn();
  } catch (e) {
    if (e instanceof RateLimitError) {
      return error(JSON.stringify({ error: "rate_limited", status: e.status, retry_after: e.retryAfter }));
    }
    if (e instanceof GitHubError) return error(JSON.stringify({ error: "github", status: e.status, message: e.message }));
    return error(JSON.stringify({ error: "internal", message: e instanceof Error ? e.message : String(e) }));
  }
}

export const handlers = {
  get_pull_request: (ctx: ToolContext, a: Args<"get_pull_request">) =>
    guard(async () => json(await ctx.client.getPullRequest(a.owner, a.repo, a.pull_number))),

  get_pull_request_diff: (ctx: ToolContext, a: Args<"get_pull_request_diff">) =>
    guard(async () => text(await ctx.client.getPullRequestDiff(a.owner, a.repo, a.pull_number))),

  list_changed_files: (ctx: ToolContext, a: Args<"list_changed_files">) =>
    guard(async () => json(await ctx.client.listChangedFiles(a.owner, a.repo, a.pull_number))),

  get_file_contents: (ctx: ToolContext, a: Args<"get_file_contents">) =>
    guard(async () => text(await ctx.client.getFileContents(a.owner, a.repo, a.path, a.ref))),

  search_code: (ctx: ToolContext, a: Args<"search_code">) =>
    guard(async () => json(await ctx.client.searchCode(a.owner, a.repo, a.query, a.limit ?? 20))),

  create_pull_request_review: (ctx: ToolContext, a: Args<"create_pull_request_review">) =>
    guard(async () => {
      if (!ctx.allowWrite) {
        return error(JSON.stringify({ error: "write_disabled", message: "set REVIEW_PILOT_ALLOW_WRITE=1 to enable" }));
      }
      const pr = await ctx.client.getPullRequest(a.owner, a.repo, a.pull_number);
      if (pr.head_sha && pr.head_sha !== a.commit_id) {
        return error(JSON.stringify({ error: "stale_head", expected: a.commit_id, actual: pr.head_sha }));
      }
      const res = await ctx.client.createReview(a.owner, a.repo, a.pull_number, {
        commit_id: a.commit_id,
        body: a.body,
        event: a.event,
        comments: a.comments.map((c) => ({ side: "RIGHT" as const, ...c })),
      });
      return text(res.html_url || String(res.id));
    }),
} satisfies { [K in keyof typeof schemas]: (ctx: ToolContext, a: Args<K>) => Promise<ToolResult> };

export type ToolName = keyof typeof schemas;
export const toolNames = Object.keys(schemas) as ToolName[];
export const writeTools: ReadonlySet<ToolName> = new Set(["create_pull_request_review"]);
