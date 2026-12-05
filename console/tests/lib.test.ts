import { describe, expect, it, vi } from "vitest";
import { ApiError, engine, errorMessage, gateway } from "@/lib/api";
import { excerpt, indexDiff } from "@/lib/diff";
import { countBySeverity, filterFindings, groupByFile, score } from "@/lib/findings";
import { parsePrInput, parseRepoInput } from "@/lib/pr";
import type { Finding } from "@/lib/types";

const f = (over: Partial<Finding>): Finding => ({
  agent: "correctness",
  path: "src/a.py",
  line: 1,
  severity: "minor",
  confidence: 0.5,
  title: "Something",
  rationale: "A rationale that is long enough.",
  ...over,
});

describe("parsePrInput", () => {
  it.each([
    ["https://github.com/acme/api/pull/42", "acme", "api", 42],
    ["github.com/acme/api/pull/42/files", "acme", "api", 42],
    ["https://github.com/acme/my.repo/pull/7?diff=split", "acme", "my.repo", 7],
    ["acme/api#42", "acme", "api", 42],
    ["  acme/api#3  ", "acme", "api", 3],
  ])("accepts %s", (input, owner, repo, number) => {
    expect(parsePrInput(input)).toMatchObject({ owner, repo, number, url: `https://github.com/${owner}/${repo}/pull/${number}` });
  });

  it.each(["", "acme/api", "https://github.com/acme/api/issues/4", "https://gitlab.com/a/b/pull/1", "acme/api#0", "a b/c#1"])(
    "rejects %j",
    (input) => expect(parsePrInput(input)).toBeNull(),
  );
});

describe("parseRepoInput", () => {
  it.each([
    ["acme/api", "acme", "api"],
    ["https://github.com/acme/api", "acme", "api"],
    ["https://github.com/acme/api.git", "acme", "api"],
    ["https://github.com/acme/api/", "acme", "api"],
    ["git@github.com:acme/api.git", "acme", "api"],
  ])("accepts %s", (input, owner, name) => {
    expect(parseRepoInput(input)).toEqual({ owner, name });
  });
  it.each(["acme", "acme/api/extra", "acme/a$b", ""])("rejects %j", (input) => expect(parseRepoInput(input)).toBeNull());
});

describe("findings", () => {
  it("scores like the engine (severity weight x confidence)", () => {
    expect(score(f({ severity: "blocker", confidence: 0.9 }))).toBe(0.9);
    expect(score(f({ severity: "nit", confidence: 1 }))).toBe(0.15);
  });

  it("groups by file, worst file first, findings by line", () => {
    const groups = groupByFile([
      f({ path: "b.py", line: 9, severity: "nit" }),
      f({ path: "a.py", line: 30, severity: "minor" }),
      f({ path: "c.py", line: 5, severity: "blocker" }),
      f({ path: "a.py", line: 2, severity: "major" }),
    ]);
    expect(groups.map((g) => g.path)).toEqual(["c.py", "a.py", "b.py"]);
    expect(groups[1].worst).toBe("major");
    expect(groups[1].findings.map((x) => x.line)).toEqual([2, 30]);
  });

  it("counts and filters", () => {
    const list = [f({ severity: "major", agent: "security" }), f({ severity: "nit" }), f({ severity: "major" })];
    expect(countBySeverity(list)).toEqual({ blocker: 0, major: 2, minor: 0, nit: 1 });
    expect(filterFindings(list, new Set(["major"]), "all")).toHaveLength(2);
    expect(filterFindings(list, new Set(["major"]), "security")).toHaveLength(1);
  });
});

const DIFF = `diff --git a/src/app.py b/src/app.py
index 111..222 100644
--- a/src/app.py
+++ b/src/app.py
@@ -10,5 +10,6 @@ def handler(req):
     user = req.user
-    q = "SELECT 1"
+    q = f"SELECT * FROM t WHERE id = {req.id}"
+    log(q)
     rows = db.execute(q)
     return rows

@@ -40,2 +41,2 @@
-old
+new
 tail
diff --git a/gone.txt b/gone.txt
deleted file mode 100644
--- a/gone.txt
+++ /dev/null
@@ -1 +0,0 @@
-bye
`;

describe("diff index", () => {
  const idx = indexDiff(DIFF);

  it("indexes files on the new side and skips deletions", () => {
    expect([...idx.keys()]).toEqual(["src/app.py"]);
  });

  it("numbers new-side lines through hunks", () => {
    const lines = idx.get("src/app.py")!;
    const added = lines.filter((l) => l.kind === "add").map((l) => [l.newLine, l.text.trim()]);
    expect(added).toEqual([
      [11, 'q = f"SELECT * FROM t WHERE id = {req.id}"'],
      [12, "log(q)"],
      [41, "new"],
    ]);
    expect(lines.find((l) => l.text === "tail")?.newLine).toBe(42);
  });

  it("excerpts a finding's span with padding", () => {
    const ex = excerpt(idx, "src/app.py", 11, 12, 1);
    expect(ex[0].kind).toBe("del");
    expect(ex.filter((l) => l.kind === "add")).toHaveLength(2);
    expect(ex[ex.length - 1].newLine).toBe(13);
  });

  it("returns nothing for lines or files outside the diff", () => {
    expect(excerpt(idx, "src/app.py", 30)).toEqual([]);
    expect(excerpt(idx, "nope.py", 1)).toEqual([]);
  });

  it("handles CRLF input", () => {
    expect(indexDiff(DIFF.replace(/\n/g, "\r\n")).get("src/app.py")?.length).toBe(idx.get("src/app.py")?.length);
  });
});

describe("api client", () => {
  const json = (status: number, body: unknown) =>
    Promise.resolve(new Response(body === undefined ? null : JSON.stringify(body), { status }));

  it("posts PR reviews as JSON to the engine", async () => {
    const fetchMock = vi.fn(() => json(202, { job_id: "abc", events: "/api/reviews/abc/events" }));
    const res = await engine.reviewPr({ pr_url: "acme/api#1", post: false }, fetchMock as unknown as typeof fetch);
    expect(res.job_id).toBe("abc");
    const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("http://localhost:8000/api/reviews/pr");
    expect(init.method).toBe("POST");
    expect(JSON.parse(String(init.body))).toEqual({ pr_url: "acme/api#1", post: false });
    expect((init.headers as Record<string, string>)["Content-Type"]).toBe("application/json");
  });

  it("raises ApiError with the FastAPI detail", async () => {
    const fetchMock = vi.fn(() => json(403, { detail: "posting is disabled on this server" }));
    await expect(engine.reviewPr({ pr_url: "a/b#1", post: true }, fetchMock as unknown as typeof fetch)).rejects.toMatchObject({
      status: 403,
      message: "posting is disabled on this server",
    });
  });

  it("maps the gateway's status codes to readable messages", async () => {
    const fetchMock = vi.fn(() => json(409, { status: "already_connected" }));
    const err = await gateway
      .connectRepo({ owner: "a", name: "b", writeEnabled: false }, fetchMock as unknown as typeof fetch)
      .catch((e) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect(err.message).toBe("already connected");
  });

  it("treats 204 as success and network failures as status 0", async () => {
    const ok = vi.fn(() => json(204, undefined));
    await expect(gateway.disconnectRepo("x", ok as unknown as typeof fetch)).resolves.toBeUndefined();
    const down = vi.fn(() => Promise.reject(new TypeError("fetch failed")));
    await expect(engine.health(down as unknown as typeof fetch)).rejects.toMatchObject({ status: 0 });
  });

  it("formats FastAPI validation error arrays", () => {
    expect(errorMessage({ detail: [{ msg: "field required" }, { msg: "too short" }] }, 422)).toBe("field required; too short");
    expect(errorMessage(null, 500)).toBe("request failed (HTTP 500)");
  });
});
