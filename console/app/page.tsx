import Link from "next/link";
import { ArchitectureDiagram } from "@/components/ArchitectureDiagram";
import { DemoVideo } from "@/components/DemoVideo";
import { ProductMockup } from "@/components/ProductMockup";
import { REPO_URL } from "@/lib/config";

const STEPS = [
  {
    n: "01",
    title: "Triage before tokens",
    body: "Generated, vendored and lock files are dropped by rules. Oversized diffs are reviewed partially and say so.",
  },
  {
    n: "02",
    title: "A crew, not one prompt",
    body: "Correctness, security, performance, tests and maintainability specialists review in parallel with retrieved repository context.",
  },
  {
    n: "03",
    title: "Every finding is checked",
    body: "Outputs are schema-validated, then anchored to a real line on the right side of the diff. Invalid ones get one bounded repair pass.",
  },
  {
    n: "04",
    title: "One review, or none",
    body: "Deduplicated, ranked and budgeted findings post as a single review. Dry-run is the default: you see it here first.",
  },
];

const CONTAINERS = [
  { name: "gateway", stack: "Java 21 · Spring Boot", body: "GitHub webhooks: HMAC check, idempotency on delivery id, per-repo rate limit, enqueue to a Redis stream." },
  { name: "engine", stack: "Python · LangGraph", body: "The review graph, CrewAI crew, BM25/LlamaIndex retrieval, PydanticAI schemas. FastAPI + SSE, CLI, worker, MCP server." },
  { name: "mcp-github", stack: "Node · TypeScript · MCP", body: "All GitHub access as MCP tools. Write tools are gated and refuse to post on a stale head SHA." },
  { name: "console", stack: "Next.js · React", body: "This site. Connect a repository, start a review, watch the graph run live and read the findings." },
];

const STACK: [string, string][] = [
  ["Orchestration", "LangGraph state machine with conditional edges, a bounded repair loop and an optional human gate"],
  ["Agents", "CrewAI crew of five specialists; falls back to a thread pool when CrewAI is unavailable"],
  ["Context", "Queries derived from changed and called symbols; BM25 by default, LlamaIndex vector index fused by reciprocal rank with the [index] extra"],
  ["Contracts", "Pydantic / PydanticAI models for every agent output; semantic validation against the diff line map"],
  ["Tools", "Model Context Protocol: a TypeScript GitHub server; the engine is also an MCP server"],
  ["Ingress", "Spring Boot gateway → Redis Streams → engine worker"],
  ["Providers", "Anthropic, OpenAI, or an offline heuristic provider for tests and demos"],
];

export default function Home() {
  return (
    <>
      {/* ---------------- hero ---------------- */}
      <section className="section xc" style={{ borderTop: 0 }}>
        <div className="gridbg" style={{ position: "absolute", inset: 0 }} aria-hidden />
        <div className="pad" style={{ position: "relative", paddingTop: "clamp(64px, 10vw, 140px)" }}>
          <div className="eyebrow">[ Multi-agent pull-request review ]</div>
          <h1 className="display" style={{ marginTop: 26, maxWidth: "11ch" }}>
            Code review that points at the line.
          </h1>
          <div className="row" style={{ marginTop: 36, alignItems: "flex-end", justifyContent: "space-between", gap: 32 }}>
            <p className="lede" style={{ margin: 0 }}>
              A LangGraph state machine runs a crew of specialist reviewers over your pull request, checks every finding against the
              diff, and posts one review — or shows it here first.
            </p>
            <div className="row">
              <Link className="btn btn-primary" href="/review">
                Review a PR →
              </Link>
              <Link className="btn" href="/connect">
                Connect a repo
              </Link>
            </div>
          </div>
        </div>
      </section>

      {/* ---------------- terminal + mockup ---------------- */}
      <section className="section xc">
        <div className="cols cols-split">
          <div className="pad-sm" style={{ display: "grid", gap: 20, alignContent: "start" }}>
            <div className="eyebrow">CLI · API · MCP</div>
            <h2 className="h3">Same graph from the terminal, the HTTP API, a webhook or an MCP client.</h2>
            <div className="panel">
              <div className="panel-head">
                <span className="lights">
                  <i />
                  <i />
                  <i />
                </span>
                zsh
              </div>
              <pre className="code">
                <span className="c"># offline: heuristic provider, no keys needed</span>
                {"\n"}
                <span className="k">$</span> pip install -e &quot;engine[dev]&quot;
                {"\n"}
                <span className="k">$</span> review-pilot diff change.patch
                {"\n\n"}
                <span className="c"># a real PR, dry-run</span>
                {"\n"}
                <span className="k">$</span> export ANTHROPIC_API_KEY=… GITHUB_TOKEN=…
                {"\n"}
                <span className="k">$</span> review-pilot review owner/repo#42
                {"\n\n"}
                <span className="c"># the console&apos;s backend</span>
                {"\n"}
                <span className="k">$</span> review-pilot serve --port 8000
              </pre>
            </div>
          </div>
          <div className="pad-sm">
            <ProductMockup />
          </div>
        </div>
      </section>

      {/* ---------------- how it works ---------------- */}
      <section className="section xc" id="how">
        <div className="pad" style={{ paddingBottom: "var(--pad)" }}>
          <div className="eyebrow">How it works</div>
          <h2 className="h2" style={{ marginTop: 18, maxWidth: "14ch" }}>
            Precision over volume.
          </h2>
        </div>
        <div className="cols cols-4" style={{ borderTop: "1px solid var(--line)" }}>
          {STEPS.map((s) => (
            <div key={s.n} className="feature">
              <span className="num">{s.n}</span>
              <h3 className="h3">{s.title}</h3>
              <p>{s.body}</p>
            </div>
          ))}
        </div>
      </section>

      {/* ---------------- architecture ---------------- */}
      <section className="section xc" id="architecture">
        <div className="pad" style={{ paddingBottom: "var(--pad)" }}>
          <div className="row" style={{ justifyContent: "space-between", alignItems: "flex-end" }}>
            <div>
              <div className="eyebrow">Architecture</div>
              <h2 className="h2" style={{ marginTop: 18 }}>
                The review graph.
              </h2>
            </div>
            <p className="muted" style={{ maxWidth: "44ch", margin: 0 }}>
              Ten typed nodes. Each emits start/end events with timing, which is exactly what the Review page streams over SSE.
            </p>
          </div>
        </div>
        <div className="pad-sm" style={{ borderTop: "1px solid var(--line)", overflowX: "auto" }}>
          <div style={{ minWidth: 760 }}>
            <ArchitectureDiagram />
          </div>
        </div>
        <div className="cols cols-4" style={{ borderTop: "1px solid var(--line)" }}>
          {CONTAINERS.map((c) => (
            <div key={c.name} className="feature" style={{ minHeight: 0 }}>
              <span className="mono">{c.name}/</span>
              <span className="pill" style={{ width: "max-content" }}>
                {c.stack}
              </span>
              <p>{c.body}</p>
            </div>
          ))}
        </div>
        <div className="pad-sm" style={{ borderTop: "1px solid var(--line)" }}>
          <div className="panel">
            <div className="panel-head">request lifecycle</div>
            <pre className="code">
              <span className="c">GitHub</span> ──webhook──▶ <span className="k">gateway</span> ──XADD review-jobs──▶ <span className="k">Redis</span>{" "}
              ──XREADGROUP──▶ <span className="k">engine worker</span>
              {"\n"}
              <span className="k">console</span> ──POST /api/reviews/pr──▶ <span className="k">engine api</span> ──SSE
              /api/reviews/:id/events──▶ <span className="k">console</span>
              {"\n"}
              <span className="k">engine</span> ──MCP stdio──▶ <span className="k">mcp-github</span> ──REST──▶ <span className="c">GitHub</span>
            </pre>
          </div>
        </div>
      </section>

      {/* ---------------- demo ---------------- */}
      <section className="section xc" id="demo">
        <div className="cols cols-split">
          <div className="pad" style={{ display: "grid", gap: 20, alignContent: "start" }}>
            <div className="eyebrow">Demo</div>
            <h2 className="h2">Watch one run.</h2>
            <p className="muted" style={{ margin: 0 }}>
              Paste a pull request, watch each node of the graph light up, then read the findings grouped by file with the diff inline.
            </p>
            <ol className="list mono small">
              <li>
                <span className="num">00:00</span> start a review from the console
              </li>
              <li>
                <span className="num">00:05</span> nodes stream in over SSE
              </li>
              <li>
                <span className="num">00:20</span> findings, filters and suggested changes
              </li>
              <li>
                <span className="num">00:35</span> connect a repository for webhooks
              </li>
            </ol>
          </div>
          <div className="pad-sm" style={{ alignSelf: "center" }}>
            <DemoVideo />
          </div>
        </div>
      </section>

      {/* ---------------- stack ---------------- */}
      <section className="section xc" id="stack">
        <div className="cols cols-split">
          <div className="pad">
            <div className="eyebrow">Specs</div>
            <h2 className="h2" style={{ marginTop: 18 }}>
              Built from parts you know.
            </h2>
          </div>
          <div className="pad">
            <dl className="kv" style={{ margin: 0 }}>
              {STACK.map(([k, v]) => (
                <div key={k} style={{ display: "contents" }}>
                  <dt>{k}</dt>
                  <dd>{v}</dd>
                </div>
              ))}
            </dl>
          </div>
        </div>
      </section>

      {/* ---------------- cta ---------------- */}
      <section className="section xc">
        <div className="pad" style={{ paddingBlock: "clamp(72px, 10vw, 140px)" }}>
          <h2 className="display" style={{ maxWidth: "12ch" }}>
            Point it at a pull request.
          </h2>
          <div className="row" style={{ marginTop: 36 }}>
            <Link className="btn btn-primary" href="/review">
              Review a PR →
            </Link>
            <a className="btn" href={`${REPO_URL}#getting-started`} target="_blank" rel="noreferrer">
              Run it locally ↗
            </a>
          </div>
        </div>
      </section>
    </>
  );
}
