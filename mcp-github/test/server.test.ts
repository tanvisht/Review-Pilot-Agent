import { Client } from "@modelcontextprotocol/sdk/client/index.js";
import { InMemoryTransport } from "@modelcontextprotocol/sdk/inMemory.js";
import { describe, expect, it } from "vitest";

import { GitHubClient } from "../src/github.js";
import { createServer, envAllowsWrite } from "../src/server.js";
import { handlers } from "../src/tools.js";
import { fakeFetch, jsonRes, PR_JSON } from "./helpers.js";

async function connect(client: GitHubClient, allowWrite = false) {
  const server = createServer({ client, allowWrite });
  const [a, b] = InMemoryTransport.createLinkedPair();
  const mcp = new Client({ name: "test", version: "0.0.0" });
  await Promise.all([server.connect(a), mcp.connect(b)]);
  return mcp;
}

const textOf = (r: any) => (r.content as { text: string }[]).map((c) => c.text).join("");

const github = () =>
  fakeFetch([
    (u, i) => (i?.method === "POST" ? jsonRes({ id: 1, html_url: "https://github.com/acme/widgets/pull/7#review-1" }) : undefined),
    (u) => (u.endsWith("/pulls/7") ? jsonRes(PR_JSON) : undefined),
  ]);

describe("MCP server", () => {
  it("lists all tools with read-only annotations", async () => {
    const mcp = await connect(new GitHubClient({ fetch: github().fetch }));
    const { tools } = await mcp.listTools();
    expect(tools.map((t) => t.name).sort()).toEqual([
      "create_pull_request_review",
      "get_file_contents",
      "get_pull_request",
      "get_pull_request_diff",
      "list_changed_files",
      "search_code",
    ]);
    const write = tools.find((t) => t.name === "create_pull_request_review")!;
    expect(write.annotations?.readOnlyHint).toBe(false);
    expect(tools.find((t) => t.name === "get_pull_request")!.annotations?.readOnlyHint).toBe(true);
  });

  it("returns PR JSON in the shape the Python engine expects", async () => {
    const mcp = await connect(new GitHubClient({ fetch: github().fetch }));
    const r = await mcp.callTool({ name: "get_pull_request", arguments: { owner: "acme", repo: "widgets", pull_number: 7 } });
    const d = JSON.parse(textOf(r));
    for (const k of ["title", "body", "author", "base_sha", "head_sha"]) expect(d).toHaveProperty(k);
  });

  it("rejects invalid arguments", async () => {
    const mcp = await connect(new GitHubClient({ fetch: github().fetch }));
    const r = await mcp
      .callTool({ name: "get_file_contents", arguments: { owner: "acme", repo: "widgets", path: "../../etc/passwd" } })
      .catch((e) => ({ isError: true, content: [{ text: String(e) }] }));
    expect(r.isError).toBe(true);
  });

  it("refuses write tools when writes are disabled", async () => {
    const { fetch, calls } = github();
    const mcp = await connect(new GitHubClient({ fetch }), false);
    const r = await mcp.callTool({
      name: "create_pull_request_review",
      arguments: { owner: "acme", repo: "widgets", pull_number: 7, commit_id: "head1234567", body: "x", comments: [] },
    });
    expect(r.isError).toBe(true);
    expect(textOf(r)).toContain("write_disabled");
    expect(calls).toHaveLength(0);
  });

  it("posts a review when writes are enabled and head is current", async () => {
    const { fetch, calls } = github();
    const mcp = await connect(new GitHubClient({ fetch }), true);
    const r = await mcp.callTool({
      name: "create_pull_request_review",
      arguments: {
        owner: "acme",
        repo: "widgets",
        pull_number: 7,
        commit_id: "head1234567",
        body: "summary",
        event: "REQUEST_CHANGES",
        comments: [{ path: "a.py", line: 4, start_line: 2, body: "bug" }],
      },
    });
    expect(r.isError).toBeFalsy();
    expect(textOf(r)).toContain("#review-1");
    const post = calls.find((c) => c.init?.method === "POST")!;
    const payload = JSON.parse(post.init!.body as string);
    expect(payload.event).toBe("REQUEST_CHANGES");
    expect(payload.comments[0]).toMatchObject({ side: "RIGHT", start_line: 2, line: 4 });
  });

  it("refuses to post against a stale head SHA", async () => {
    const { fetch, calls } = github();
    const mcp = await connect(new GitHubClient({ fetch }), true);
    const r = await mcp.callTool({
      name: "create_pull_request_review",
      arguments: { owner: "acme", repo: "widgets", pull_number: 7, commit_id: "oldsha0000", body: "x", comments: [] },
    });
    expect(r.isError).toBe(true);
    expect(JSON.parse(textOf(r))).toMatchObject({ error: "stale_head", actual: "head1234567" });
    expect(calls.some((c) => c.init?.method === "POST")).toBe(false);
  });

  it("reports rate limits as structured tool errors", async () => {
    const { fetch } = fakeFetch([() => new Response("", { status: 429, headers: { "retry-after": "600" } })]);
    const res = await handlers.get_pull_request_diff(
      { client: new GitHubClient({ fetch, sleep: async () => {} }), allowWrite: false },
      { owner: "acme", repo: "widgets", pull_number: 7 },
    );
    expect(res.isError).toBe(true);
    expect(JSON.parse(res.content[0].text)).toEqual({ error: "rate_limited", status: 429, retry_after: 600 });
  });
});

describe("envAllowsWrite", () => {
  it.each([
    ["1", true],
    ["true", true],
    [" YES ", true],
    ["0", false],
    ["", false],
    [undefined, false],
  ])("%s -> %s", (v, expected) => {
    expect(envAllowsWrite({ REVIEW_PILOT_ALLOW_WRITE: v } as NodeJS.ProcessEnv)).toBe(expected);
  });
});
