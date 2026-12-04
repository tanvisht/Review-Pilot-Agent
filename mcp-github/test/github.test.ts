import { describe, expect, it, vi } from "vitest";

import { GitHubClient, GitHubError, parseNextLink, RateLimitError, rateLimitWait } from "../src/github.js";
import { fakeFetch, jsonRes, PR_JSON } from "./helpers.js";

describe("parseNextLink", () => {
  it("extracts rel=next", () => {
    const link =
      '<https://api.github.com/x?page=2>; rel="next", <https://api.github.com/x?page=5>; rel="last"';
    expect(parseNextLink(link)).toBe("https://api.github.com/x?page=2");
  });
  it("returns null without next", () => {
    expect(parseNextLink('<https://api.github.com/x?page=1>; rel="prev"')).toBeNull();
    expect(parseNextLink(null)).toBeNull();
  });
});

describe("rateLimitWait", () => {
  it("prefers Retry-After", () => {
    expect(rateLimitWait(new Response("", { status: 429, headers: { "retry-after": "7" } }), 0)).toBe(7);
  });
  it("uses x-ratelimit-reset when remaining is 0", () => {
    const res = new Response("", { status: 403, headers: { "x-ratelimit-remaining": "0", "x-ratelimit-reset": "1010" } });
    expect(rateLimitWait(res, 1_000_000)).toBe(10);
  });
  it("ignores plain 403 (permission denied)", () => {
    expect(rateLimitWait(new Response("", { status: 403 }), 0)).toBeNull();
    expect(rateLimitWait(new Response("", { status: 500 }), 0)).toBeNull();
  });
});

describe("GitHubClient", () => {
  it("maps pull request fields and sends auth headers", async () => {
    const { fetch, calls } = fakeFetch([(u) => (u.endsWith("/repos/acme/widgets/pulls/7") ? jsonRes(PR_JSON) : undefined)]);
    const c = new GitHubClient({ token: "t0k", fetch });
    const pr = await c.getPullRequest("acme", "widgets", 7);
    expect(pr).toMatchObject({ title: "Add pagination", author: "octocat", base_sha: "base000", head_sha: "head1234567" });
    const h = calls[0].init!.headers as Record<string, string>;
    expect(h.Authorization).toBe("Bearer t0k");
    expect(h["X-GitHub-Api-Version"]).toBe("2022-11-28");
  });

  it("omits Authorization without a token", async () => {
    const { fetch, calls } = fakeFetch([() => jsonRes(PR_JSON)]);
    await new GitHubClient({ fetch }).getPullRequest("acme", "widgets", 7);
    expect((calls[0].init!.headers as Record<string, string>).Authorization).toBeUndefined();
  });

  it("requests the diff media type", async () => {
    const { fetch, calls } = fakeFetch([() => new Response("diff --git a/x b/x\n")]);
    const diff = await new GitHubClient({ fetch }).getPullRequestDiff("acme", "widgets", 7);
    expect(diff).toContain("diff --git");
    expect((calls[0].init!.headers as Record<string, string>).Accept).toBe("application/vnd.github.v3.diff");
  });

  it("follows Link pagination for changed files", async () => {
    const page1 = Array.from({ length: 100 }, (_, i) => ({ filename: `f${i}.py`, status: "modified", additions: 1, deletions: 0, changes: 1 }));
    const page2 = [{ filename: "last.py", status: "renamed", previous_filename: "old.py", additions: 0, deletions: 0, changes: 0 }];
    const { fetch, calls } = fakeFetch([
      (u) =>
        u.includes("page=2")
          ? jsonRes(page2)
          : u.includes("/files")
            ? jsonRes(page1, { headers: { link: '<https://api.github.com/repos/acme/widgets/pulls/7/files?per_page=100&page=2>; rel="next"' } })
            : undefined,
    ]);
    const files = await new GitHubClient({ fetch }).listChangedFiles("acme", "widgets", 7);
    expect(files).toHaveLength(101);
    expect(files[100]).toEqual({ filename: "last.py", status: "renamed", previous_filename: "old.py", additions: 0, deletions: 0, changes: 0 });
    expect(calls).toHaveLength(2);
  });

  it("caps pagination at maxPages", async () => {
    const { fetch, calls } = fakeFetch([
      () => jsonRes([{ filename: "a" }], { headers: { link: '<https://api.github.com/loop?page=2>; rel="next"' } }),
    ]);
    const files = await new GitHubClient({ fetch }).listChangedFiles("acme", "widgets", 7, 3);
    expect(files).toHaveLength(3);
    expect(calls).toHaveLength(3);
  });

  it("encodes file paths and ref", async () => {
    const { fetch, calls } = fakeFetch([() => new Response("print('hi')\n")]);
    const body = await new GitHubClient({ fetch }).getFileContents("acme", "widgets", "src/my file.py", "feature/x");
    expect(body).toBe("print('hi')\n");
    expect(calls[0].url).toBe("https://api.github.com/repos/acme/widgets/contents/src/my%20file.py?ref=feature%2Fx");
  });

  it("scopes code search to the repo", async () => {
    const { fetch, calls } = fakeFetch([() => jsonRes({ items: [{ path: "a.py", html_url: "u1" }, { path: "b.py", html_url: "u2" }] })]);
    const items = await new GitHubClient({ fetch }).searchCode("acme", "widgets", "eval(", 1);
    expect(items).toEqual([{ path: "a.py", url: "u1" }]);
    expect(decodeURIComponent(calls[0].url)).toContain("eval( repo:acme/widgets");
  });

  it("sleeps through a short rate limit and retries once", async () => {
    let n = 0;
    const { fetch } = fakeFetch([
      () => (n++ === 0 ? new Response("", { status: 429, headers: { "retry-after": "2" } }) : jsonRes(PR_JSON)),
    ]);
    const sleep = vi.fn(async () => {});
    const pr = await new GitHubClient({ fetch, sleep }).getPullRequest("acme", "widgets", 7);
    expect(pr.number).toBe(7);
    expect(sleep).toHaveBeenCalledWith(2000);
  });

  it("throws RateLimitError with retryAfter when the wait is too long", async () => {
    const { fetch } = fakeFetch([
      () => new Response("", { status: 403, headers: { "x-ratelimit-remaining": "0", "x-ratelimit-reset": "4600" } }),
    ]);
    const sleep = vi.fn(async () => {});
    const c = new GitHubClient({ fetch, sleep, now: () => 1_000_000, maxRateLimitWait: 30 });
    const err = await c.getPullRequest("acme", "widgets", 7).catch((e) => e);
    expect(err).toBeInstanceOf(RateLimitError);
    expect(err.retryAfter).toBe(3600);
    expect(sleep).not.toHaveBeenCalled();
  });

  it("surfaces GitHub error messages", async () => {
    const { fetch } = fakeFetch([() => jsonRes({ message: "Bad credentials" }, { status: 401 })]);
    const err = await new GitHubClient({ fetch }).getPullRequest("acme", "widgets", 7).catch((e) => e);
    expect(err).toBeInstanceOf(GitHubError);
    expect(err.status).toBe(401);
    expect(err.message).toContain("Bad credentials");
  });

  it("posts reviews as JSON", async () => {
    const { fetch, calls } = fakeFetch([(u, i) => (i?.method === "POST" ? jsonRes({ id: 99, html_url: "https://r" }) : undefined)]);
    const res = await new GitHubClient({ fetch }).createReview("acme", "widgets", 7, {
      commit_id: "head1234567",
      body: "summary",
      event: "COMMENT",
      comments: [{ path: "a.py", line: 3, side: "RIGHT", body: "x" }],
    });
    expect(res).toEqual({ id: 99, html_url: "https://r" });
    expect(JSON.parse(calls[0].init!.body as string).comments[0].path).toBe("a.py");
    expect((calls[0].init!.headers as Record<string, string>)["Content-Type"]).toBe("application/json");
  });
});
