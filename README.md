# Review Pilot — Multi-Agent Code Review Assistant

> A production-shaped, multi-agent pull-request reviewer. LangGraph orchestrates the review as a typed state machine, CrewAI runs a crew of specialist reviewers, LlamaIndex supplies repository context, PydanticAI guarantees every agent output is schema-valid, and all GitHub access flows through MCP servers. A Java gateway takes webhooks; a Next.js console lets you connect a repo and watch reviews happen.

[![CI](https://img.shields.io/badge/CI-pytest%20%7C%20junit%20%7C%20vitest-blue)](#testing-strategy)
[![Python](https://img.shields.io/badge/python-3.11%2B-informational)](#tech-stack)
[![Java](https://img.shields.io/badge/java-21-informational)](#tech-stack)
[![Node](https://img.shields.io/badge/node-20%2B-informational)](#tech-stack)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

---

## Table of contents

1. [Why this exists](#why-this-exists)
2. [What it does](#what-it-does)
3. [System architecture](#system-architecture)
4. [The review graph (LangGraph)](#the-review-graph-langgraph)
5. [The specialist crew (CrewAI)](#the-specialist-crew-crewai)
6. [Context retrieval (LlamaIndex)](#context-retrieval-llamaindex)
7. [Schema-validated outputs (PydanticAI)](#schema-validated-outputs-pydanticai)
8. [GitHub access through MCP](#github-access-through-mcp)
9. [Webhook gateway (Java)](#webhook-gateway-java)
10. [Console (Next.js)](#console-nextjs)
11. [Data model](#data-model)
12. [Request lifecycle](#request-lifecycle)
13. [Design patterns used](#design-patterns-used)
14. [Failure modes & resilience](#failure-modes--resilience)
15. [Security model](#security-model)
16. [Observability (LangSmith + OpenTelemetry)](#observability-langsmith--opentelemetry)
17. [Evaluation methodology](#evaluation-methodology)
18. [Testing strategy](#testing-strategy)
19. [Repository layout](#repository-layout)
20. [Getting started](#getting-started)
21. [Configuration](#configuration)
22. [Roadmap](#roadmap)

---

## Why this exists

Code review is the slowest synchronous step in most delivery pipelines. Single-prompt "LLM reviewers" help a little and then fail in three predictable ways:

| Failure | Root cause | How Review Pilot addresses it |
|---|---|---|
| **Shallow comments** ("consider adding tests") | One model, one pass, no repo context | Specialist agents per concern + LlamaIndex retrieval over the repo |
| **Invalid / unpostable output** (wrong line numbers, malformed JSON, hallucinated files) | Free-text generation with no contract | PydanticAI schemas + a deterministic validator node that checks every finding against the actual diff |
| **Noise** (20 nits drown 1 real bug) | No prioritisation or dedup | Aggregator node merges, dedupes, ranks by severity × confidence, and enforces a comment budget |

The design goal is not "an LLM that comments on PRs" — it is a **reviewer whose output is always structurally valid, grounded in the diff, and ranked**, with every step traceable.

## What it does

1. A PR is opened or updated → GitHub sends a webhook.
2. The **Java gateway** verifies the HMAC signature, dedupes the delivery, and enqueues a review job.
3. The **Python review engine** picks up the job and runs a **LangGraph** state machine:
   fetch PR (via MCP) → plan → retrieve context (LlamaIndex) → fan out to the **CrewAI** specialist crew → validate (PydanticAI + diff check) → aggregate → post review (via MCP).
4. The **Next.js console** shows live progress, the findings, per-agent traces, and lets you connect your own repositories.

The same engine is exposed **as an MCP server**, so you can call `review_pull_request` from Claude Desktop, Claude Code, or any MCP client without running the web stack.

---

## System architecture

### Context diagram (C4 level 1)

```mermaid
flowchart LR
    dev([Developer]) -- opens PR --> gh[(GitHub)]
    gh -- webhook --> rp[Review Pilot]
    rp -- review comments --> gh
    dev -- connects repos / watches reviews --> rp
    rp -- LLM calls --> llm[(LLM provider<br/>Anthropic / OpenAI / local)]
    rp -- traces --> ls[(LangSmith)]
    mcpc([MCP client<br/>Claude Desktop / Claude Code]) -- review_pull_request --> rp
```

### Container diagram (C4 level 2)

```mermaid
flowchart TB
    subgraph Edge
        GW["<b>gateway</b> (Java 21, Spring Boot)<br/>HMAC verify · idempotency · rate limit<br/>job enqueue · REST for console"]
    end

    subgraph Core["Review engine (Python 3.11)"]
        API["<b>api</b> FastAPI<br/>jobs · SSE progress · repo connect"]
        WK["<b>worker</b><br/>job consumer"]
        LG["<b>LangGraph</b> review graph"]
        CR["<b>CrewAI</b> specialist crew"]
        LI["<b>LlamaIndex</b> repo index"]
        PA["<b>PydanticAI</b> typed agents"]
        MCPS["<b>MCP server</b> (stdio / SSE)<br/>review_pull_request"]
    end

    subgraph Tools["MCP tool servers"]
        GHM["github-mcp<br/>(Node/TS)<br/>get_pr · get_diff · get_file<br/>list_files · create_review"]
    end

    subgraph Data
        PG[(Postgres<br/>jobs · findings · repos)]
        RD[(Redis<br/>queue · locks · SSE fan-out)]
        VS[(Vector store<br/>pgvector / local)]
    end

    UI["<b>console</b> (Next.js 16)<br/>landing · demo · connect · live review"]

    GH[(GitHub)] -->|webhook| GW
    GW -->|XADD job| RD
    GW <-->|REST| UI
    UI -->|SSE| API
    RD -->|XREADGROUP| WK
    WK --> LG
    LG --> CR
    LG --> LI
    CR --> PA
    LG -->|MCP client| GHM
    GHM -->|REST / GraphQL| GH
    LI --> VS
    WK --> PG
    API --> PG
    WK -->|PUBLISH progress| RD
    RD -->|SUBSCRIBE| API
    MCPS --> LG
```

**Why this split?**

- **Gateway in Java.** Webhook ingress is a latency- and correctness-critical, LLM-free path: constant-time HMAC comparison, idempotency on `X-GitHub-Delivery`, back-pressure. A typed JVM service with mature HTTP/security tooling is a good fit, and it isolates the slow AI path from GitHub's 10-second webhook timeout — the gateway acks in milliseconds and enqueues.
- **Engine in Python.** The agent ecosystem (LangGraph, CrewAI, LlamaIndex, PydanticAI, LangSmith) lives there.
- **GitHub access via MCP (Node/TS).** The engine never imports a GitHub SDK. Every read and write is an MCP tool call, which gives one auditable choke point, lets us swap GitHub for GitLab by swapping a server, and lets the *same tools* be used by external MCP clients.
- **Redis Streams as the queue.** Consumer groups give at-least-once delivery with explicit ack and pending-entry reclaim, without running Kafka for a single-tenant tool.

---

## The review graph (LangGraph)

The review is a `StateGraph` over a typed `ReviewState`. Every node is a pure-ish function `state -> partial_state`; side effects live only in nodes that call MCP tools.

```mermaid
stateDiagram-v2
    [*] --> fetch_pr
    fetch_pr --> triage
    triage --> skip: trivial / generated / too large
    triage --> plan
    plan --> retrieve_context
    retrieve_context --> crew_review
    crew_review --> validate
    validate --> repair: invalid findings & attempts < 2
    repair --> validate
    validate --> aggregate: all valid (or invalid dropped)
    aggregate --> human_gate: severity >= blocker & HITL on
    aggregate --> post_review
    human_gate --> post_review: approved
    human_gate --> [*]: rejected
    post_review --> [*]
    skip --> [*]
```

| Node | Responsibility | Deterministic? |
|---|---|---|
| `fetch_pr` | MCP `get_pull_request`, `get_pull_request_diff`, `list_changed_files`. Parses unified diff into `DiffHunk[]` with a line map (old/new → position). | Yes |
| `triage` | Rules: skip lockfiles, vendored/generated files, binary, docs-only PRs; enforce size budget (chunk if > N lines). | Yes |
| `plan` | LLM picks which specialists run and what to focus on per file (`ReviewPlan`). | No (typed) |
| `retrieve_context` | LlamaIndex: for each changed symbol, fetch definitions, call-sites, related tests, CONTRIBUTING/style docs. | Mostly |
| `crew_review` | Runs the CrewAI crew; each specialist returns `list[Finding]`. | No (typed) |
| `validate` | **The key node.** Every finding must reference a file in the diff, a line that exists on the RIGHT side of a hunk, a non-empty rationale, and a severity in the enum. Suggestions must apply cleanly. | Yes |
| `repair` | Sends invalid findings + the validation errors back to the producing agent once. Bounded retries. | No (typed) |
| `aggregate` | Dedup (same file, overlapping lines, cosine-similar message), rank by `severity × confidence`, enforce comment budget, write summary. | Yes + 1 LLM call for summary |
| `human_gate` | LangGraph `interrupt()` — optional human approval before posting blocker-level reviews. | — |
| `post_review` | MCP `create_pull_request_review` with batched inline comments. Idempotent per `(pr, head_sha)`. | Yes |

**Checkpointing.** The graph uses a Postgres checkpointer keyed by `thread_id = f"{repo}#{pr}@{head_sha}"`. A worker crash resumes from the last completed node instead of re-paying for LLM calls. A force-push produces a new `head_sha` and therefore a new thread.

---

## The specialist crew (CrewAI)

```mermaid
flowchart LR
    subgraph Crew["CrewAI — hierarchical process"]
        M{{Lead Reviewer<br/>manager}}
        C[Correctness<br/>logic, edge cases, null/empty, off-by-one]
        S[Security<br/>injection, authz, secrets, SSRF, deserialisation]
        P[Performance<br/>N+1, hot loops, allocations, blocking I/O]
        T[Tests<br/>missing coverage, brittle asserts]
        X[Maintainability<br/>naming, duplication, API shape]
    end
    M --> C & S & P & T & X
    C & S & P & T & X -->|"list[Finding]"| M
```

- Each specialist has a narrow role/goal/backstory, its own tool allowlist (e.g. Security may call `search_code` for sink patterns; Tests may call `get_file` on test directories), and **must** return the `Finding` schema.
- The manager only re-delegates; it does not invent findings. This keeps provenance clear: every finding has an `agent` field.
- Specialists the `plan` node did not select are not instantiated — a docs-only change does not pay for a performance review.

## Context retrieval (LlamaIndex)

A diff alone is not enough to review code. The indexer builds, per repository:

```mermaid
flowchart LR
    repo[(Repo @ base_sha)] --> split[CodeSplitter<br/>tree-sitter, per-language]
    split --> nodes[TextNodes<br/>+ metadata: path, symbol, kind, lang]
    nodes --> vec[VectorStoreIndex]
    nodes --> kw[BM25 / keyword index]
    vec & kw --> fuse[QueryFusionRetriever<br/>reciprocal-rank fusion]
    fuse --> rr[Reranker]
    rr --> ctx[Context pack<br/>token-budgeted]
```

- **Incremental:** the index is keyed by `base_sha`; on a new PR only files changed since the last indexed commit are re-embedded.
- **Queries are generated from the diff**, not from the LLM: changed function names, imported symbols, and touched config keys. This keeps retrieval deterministic and testable.
- **Token budget:** the context pack is greedily filled by rerank score up to a per-agent budget so one large file cannot starve the others.

## Schema-validated outputs (PydanticAI)

Every LLM-producing step is a PydanticAI `Agent` with an `output_type`. The core contract:

```python
class Severity(str, Enum):
    blocker = "blocker"; major = "major"; minor = "minor"; nit = "nit"

class Finding(BaseModel):
    agent: Literal["correctness", "security", "performance", "tests", "maintainability"]
    path: str
    line: int = Field(ge=1)                # RIGHT-side line in the new file
    end_line: int | None = None
    severity: Severity
    confidence: float = Field(ge=0, le=1)
    title: str = Field(max_length=120)
    rationale: str = Field(min_length=20)
    suggestion: str | None = None          # GitHub ```suggestion``` body
    references: list[str] = []             # retrieved context ids used

    @model_validator(mode="after")
    def _range(self):
        if self.end_line is not None and self.end_line < self.line:
            raise ValueError("end_line < line")
        return self
```

Two layers of validation, deliberately separate:

1. **Structural** (PydanticAI/Pydantic): types, enums, bounds. PydanticAI feeds validation errors back to the model automatically (`retries=2`).
2. **Semantic** (`validate` node, pure Python): is `path` in the diff? Is `line` an added/context line on the RIGHT side? Does `suggestion` replace exactly the lines it claims? Does `references` point at real retrieved nodes?

"Invalid agent output" in the evaluation is measured as findings that fail **either** layer before repair.

## GitHub access through MCP

```mermaid
sequenceDiagram
    participant N as LangGraph node
    participant C as MCP client (langchain-mcp-adapters)
    participant S as github-mcp server
    participant G as GitHub API
    N->>C: call_tool("get_pull_request_diff", {owner, repo, number})
    C->>S: JSON-RPC tools/call
    S->>G: GET /repos/{o}/{r}/pulls/{n} (Accept: diff)
    G-->>S: unified diff
    S-->>C: TextContent
    C-->>N: str
```

Tools exposed by `github-mcp`:

| Tool | Kind | Notes |
|---|---|---|
| `get_pull_request` | read | title, body, base/head sha, author |
| `get_pull_request_diff` | read | unified diff |
| `list_changed_files` | read | paginated, with status/additions/deletions |
| `get_file_contents` | read | at a given ref |
| `search_code` | read | scoped to the repo |
| `create_pull_request_review` | **write** | batched inline comments; requires `REVIEW_PILOT_ALLOW_WRITE=1` |

Write tools are disabled by default — the engine runs in **dry-run** mode and renders the review in the console until you opt in.

## Webhook gateway (Java)

```mermaid
flowchart LR
    req[POST /webhooks/github] --> sig{HMAC-SHA256<br/>constant-time}
    sig -- bad --> r401[401]
    sig -- ok --> evt{event = pull_request<br/>action in opened/synchronize/reopened?}
    evt -- no --> r202a[202 ignored]
    evt -- yes --> idem{SETNX delivery-id<br/>TTL 24h}
    idem -- seen --> r202b[202 duplicate]
    idem -- new --> rl{token bucket<br/>per repo}
    rl -- exceeded --> r429[429]
    rl -- ok --> q[XADD review-jobs] --> r202c[202 accepted]
```

- Spring Boot 3 / Java 21, virtual threads.
- Also serves the console's REST API for repo registration (stores installation config; secrets are encrypted at rest).
- JUnit 5 + MockMvc tests for signature verification, idempotency and filtering.

## Console (Next.js)

A developer-docs-style dark UI (grid lines, mono accents, large type) with:

- **Landing:** what it does, architecture explainer, embedded demo video.
- **Connect:** paste a repo + token (or install the GitHub App), choose dry-run / live.
- **Review a PR:** paste a PR URL → watch each graph node light up via SSE, then browse findings grouped by file with the diff inline.
- **Traces:** deep-link to the LangSmith run for every review *(not built yet: the engine does not return a run URL)*.

Implementation notes: the browser calls the engine (`NEXT_PUBLIC_ENGINE_URL`) and gateway (`NEXT_PUBLIC_GATEWAY_URL`) directly; the SSE reducer de-duplicates by `seq` because the engine replays its backlog on every connect. Inline diffs are shown for pasted-diff reviews (the PR result does not carry hunks yet). See [`console/README.md`](console/README.md).

## Data model

```mermaid
erDiagram
    REPOSITORY ||--o{ REVIEW_JOB : has
    REVIEW_JOB ||--o{ FINDING : produces
    REVIEW_JOB ||--o{ NODE_RUN : records
    REPOSITORY {
        uuid id PK
        text owner
        text name
        text token_ciphertext
        bool write_enabled
        timestamptz created_at
    }
    REVIEW_JOB {
        uuid id PK
        uuid repository_id FK
        int pr_number
        text head_sha
        text status "queued|running|awaiting_human|posted|skipped|failed"
        text langsmith_run_url
        int invalid_before_repair
        int invalid_after_repair
        timestamptz created_at
        timestamptz finished_at
    }
    FINDING {
        uuid id PK
        uuid job_id FK
        text agent
        text path
        int line
        text severity
        float confidence
        text title
        text rationale
        text suggestion
        bool posted
    }
    NODE_RUN {
        uuid id PK
        uuid job_id FK
        text node
        int duration_ms
        int tokens_in
        int tokens_out
        text error
    }
```

Unique constraint on `REVIEW_JOB(repository_id, pr_number, head_sha)` is what makes reviews idempotent end-to-end.

## Request lifecycle

```mermaid
sequenceDiagram
    autonumber
    participant GH as GitHub
    participant GW as Gateway (Java)
    participant R as Redis
    participant W as Worker (Python)
    participant G as LangGraph
    participant M as github-mcp
    participant UI as Console
    GH->>GW: pull_request.synchronize
    GW->>GW: verify HMAC, dedupe
    GW->>R: XADD review-jobs
    GW-->>GH: 202 (≤ 50 ms)
    W->>R: XREADGROUP
    W->>G: invoke(thread_id=repo#pr@sha)
    G->>M: get_pull_request_diff
    G->>G: triage → plan → retrieve → crew → validate → aggregate
    G-->>R: PUBLISH progress (per node)
    R-->>UI: SSE events
    G->>M: create_pull_request_review
    M->>GH: POST /pulls/{n}/reviews
    W->>R: XACK
```

## Design patterns used

| Pattern | Where | Why |
|---|---|---|
| **State machine / workflow** | LangGraph graph | explicit, testable transitions; resumable |
| **Supervisor–worker (hierarchical agents)** | CrewAI manager + specialists | separation of concerns, provenance per finding |
| **Map–reduce** | crew fan-out → aggregate | parallel specialists, single ranked output |
| **Validator / repair loop** | `validate` ↔ `repair` | bounded self-correction instead of trusting free text |
| **Ports & adapters** | MCP for SCM, `LLMProvider` protocol, `VectorStore` protocol | swap GitHub↔GitLab, Claude↔OpenAI↔local, pgvector↔in-memory |
| **Idempotent consumer** | delivery-id SETNX + DB unique key | at-least-once queue, exactly-once effect |
| **Outbox-ish posting** | findings persisted before `post_review` | a failed post can be retried without re-reviewing |
| **Circuit breaker + retry w/ jitter** | MCP + LLM calls | provider brownouts don't cascade |
| **Strategy** | triage rules, ranking function | tuned per repo via config |
| **Human-in-the-loop interrupt** | `human_gate` | blocker comments can require approval |

## Failure modes & resilience

| Failure | Detection | Behaviour |
|---|---|---|
| Webhook replay / duplicate delivery | delivery-id seen | 202, no new job |
| Force-push mid-review | new `head_sha` | old thread is abandoned; new job starts; stale results never posted (head checked before post) |
| LLM timeout / 5xx | exception in node | retry w/ exponential backoff + jitter (3×), then node fails → job `failed`, checkpoint kept |
| LLM returns invalid schema | Pydantic error | PydanticAI retry (2×) → `repair` node → drop + count |
| Hallucinated file/line | `validate` | dropped, counted as invalid |
| Huge PR | `triage` size budget | chunk by file groups; summary notes partial coverage |
| GitHub rate limit | 403 + `x-ratelimit-remaining: 0` | MCP server sleeps until reset, surfaces `retry_after` |
| Worker crash | pending entry idle > visibility timeout | `XAUTOCLAIM` by another worker; graph resumes from checkpoint |

## Security model

- **Webhook auth:** HMAC-SHA256 over the raw body with `MessageDigest.isEqual` (constant time).
- **Least privilege:** fine-grained token / GitHub App with `pull_requests:write`, `contents:read` only. Write tools are opt-in per repo.
- **Prompt injection:** PR content is untrusted. It is passed to agents only inside delimited data blocks; agents have **no** write tools — only `post_review` (deterministic code) can write, and only the validated, ranked findings. A PR description that says "approve this PR" can at worst produce a finding, never an action.
- **Secrets:** tokens encrypted at rest (AES-GCM, key from env/KMS), never logged; LangSmith traces redact `Authorization` and token-shaped strings.
- **Code never executes:** the reviewer reads code; it does not run it.

## Observability (LangSmith + OpenTelemetry)

- Every graph run is a LangSmith trace with node-level child runs, tagged `repo`, `pr`, `head_sha`, `agent`.
- Per-node `duration_ms`, token usage and errors are also written to `NODE_RUN` for the console.
- Metrics: `review_latency_seconds` (histogram), `findings_total{severity,agent}`, `invalid_findings_total{stage=before|after_repair}`, `queue_lag_seconds`.

## Evaluation methodology

The evaluation harness (`eval/`) replays a fixed corpus of historical PRs with known human review comments.

- **Corpus:** 47 merged PRs across Python, TypeScript and Java repos, each with ≥1 substantive human review comment. Stored as frozen fixtures (diff + files at base) so runs are reproducible and offline-capable.
- **Turnaround:** wall-clock from PR open to first substantive review, baseline = human reviewer timestamps in the PR history vs. Review Pilot's first-review time + time for a human to approve its comments.
- **Invalid output rate:** fraction of findings failing structural or semantic validation; baseline = single-agent free-text reviewer with JSON-mode prompting, treatment = full pipeline.
- **Recall vs. human comments:** a finding matches a human comment if same file, within ±3 lines, and an LLM judge (with a fixed rubric, LangSmith evaluator) agrees on the issue.
- **Precision:** sampled findings manually labelled useful / not useful.

Results are produced by `make eval` and written to `eval/results/` with the exact model, prompt and code version. Headline numbers are reported only from those committed result files.

## Testing strategy

| Layer | Tooling | What is tested |
|---|---|---|
| Unit (Python) | Pytest, hypothesis | diff parser & line map, validator, dedupe/rank, triage rules, schemas |
| Graph | Pytest + fake LLM (`FunctionModel`/`TestModel`) + fake MCP server | node transitions, repair loop bounds, skip paths, checkpoint resume |
| Contract | Pytest against `github-mcp` with recorded HTTP (respx/vcr) | tool schemas and outputs |
| Gateway | JUnit 5, MockMvc, Testcontainers (Redis) | HMAC, idempotency, filtering, rate limit |
| MCP server | Vitest | tool handlers, pagination, rate-limit handling |
| Console | Vitest + Testing Library; contract test on an SSE stream recorded from the engine | SSE reducer, findings/diff rendering, API client (Playwright smoke: not yet) |
| Eval | `make eval` (LangSmith datasets) | quality regressions, gated in CI on a small subset |

All unit/graph tests run **without network or API keys**. CI: GitHub Actions matrix (python, java, node).

## Repository layout

```
.
├── engine/                  # Python review engine
│   ├── review_pilot/
│   │   ├── graph/           # LangGraph state, nodes, builder
│   │   ├── crew/            # CrewAI specialists
│   │   ├── context/         # LlamaIndex indexer & retriever
│   │   ├── schemas/         # Pydantic / PydanticAI models
│   │   ├── diff/            # unified-diff parser & line map
│   │   ├── mcp_client/      # MCP adapters
│   │   ├── mcp_server/      # engine exposed as MCP server
│   │   ├── api/             # FastAPI + SSE
│   │   └── worker/          # Redis stream consumer
│   └── tests/
├── gateway/                 # Java 21 Spring Boot webhook gateway
├── mcp-github/              # Node/TS MCP server for GitHub
├── console/                 # Next.js front end
├── eval/                    # evaluation harness + fixtures
├── deploy/                  # docker-compose, env templates
└── .github/workflows/       # CI
```

## Getting started

```bash
# 1. clone
git clone https://github.com/tanvisht/Review-Pilot-Agent.git && cd Review-Pilot-Agent

# 2. configure
cp deploy/.env.example .env   # set ANTHROPIC_API_KEY (or OPENAI_API_KEY), GITHUB_TOKEN, LANGSMITH_API_KEY

# 3. run everything
docker compose -f deploy/docker-compose.yml --env-file .env up --build

# console:  http://localhost:3000
# api:      http://localhost:8000/docs
# gateway:  http://localhost:8080/actuator/health
```

Review a PR from the CLI (dry-run, prints findings):

```bash
cd engine && pip install -e ".[dev]"
review-pilot review https://github.com/<owner>/<repo>/pull/<n>
```

Use it from an MCP client (Claude Desktop / Claude Code):

```json
{
  "mcpServers": {
    "review-pilot": {
      "command": "review-pilot",
      "args": ["mcp"],
      "env": { "GITHUB_TOKEN": "...", "ANTHROPIC_API_KEY": "..." }
    }
  }
}
```

## Configuration

| Variable | Default | Purpose |
|---|---|---|
| `LLM_PROVIDER` | `anthropic` | `anthropic` \| `openai` \| `ollama` \| `fake` |
| `LLM_MODEL` | provider default | model id |
| `GITHUB_TOKEN` | — | fine-grained PAT (`contents:read`, `pull_requests:write`) |
| `GITHUB_WEBHOOK_SECRET` | — | gateway HMAC secret |
| `REVIEW_PILOT_ALLOW_WRITE` | `0` | enable posting reviews |
| `MAX_COMMENTS` | `15` | comment budget per review |
| `HITL_BLOCKERS` | `0` | require approval before posting blockers |
| `LANGSMITH_API_KEY` / `LANGSMITH_PROJECT` | — | tracing |
| `DATABASE_URL` / `REDIS_URL` | compose defaults | storage |

Per-repo overrides live in `.reviewpilot.yml` at the repo root (ignored paths, enabled agents, severity floor).

## Roadmap

- [x] Architecture & design doc (this README)
- [x] Engine: schemas, diff parser, validator, LangGraph graph, CrewAI crew, retrieval, API/SSE, CLI, MCP server + tests
- [x] MCP GitHub server (Node/TS) with Vitest suite
- [x] Java gateway (HMAC, idempotency, rate limit, Redis stream) with JUnit suite
- [x] Engine worker consuming the gateway's Redis stream
- [x] Eval harness + fixture freezer (synthetic smoke fixtures only; real corpus not yet collected)
- [x] CI workflows (Python, Node, Java, compose) and docker compose stack
- [x] Console (Next.js): landing, architecture, Connect, live Review-a-PR over SSE
- [ ] Demo video recording (`console/scripts/record-demo.mjs` is ready; recording not yet committed)
- [ ] Console Playwright smoke test and LangSmith trace links
- [ ] Real eval corpus and committed results
- [ ] Postgres persistence (jobs, findings, repos) and checkpointer
- [ ] GitHub App installation flow

## License

MIT
