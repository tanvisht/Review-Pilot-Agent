# Build notes

Working log for the day-by-day build. The README is the design spec; this file records what
is actually done, what was verified where, and what still needs a tool or credential.

## Status by day

- **Day 1** — README architecture/design doc.
- **Day 2** — `engine/` package (schemas, diff parser, validator, aggregator, triage, LangGraph
  graph, providers, CrewAI crew, retrieval, MCP client/server, FastAPI + SSE, CLI). Offline pytest suite.
- **Day 3** (2026-12-04)
  - `mcp-github/`: TypeScript MCP server (6 tools, write-gated, stale-head guard, pagination,
    rate-limit handling). Vitest: 29 tests, passing locally (Node 24). Verified end to end over
    stdio from the Python MCP client.
  - `gateway/`: Java 21 / Spring Boot 3.5 webhook gateway + `/api/repos`. JUnit/MockMvc suite and
    a Testcontainers Redis test. **Not compiled locally** (no JDK on the dev machine); the CI
    `gateway (JUnit)` job (`mvn verify`, Temurin 21) passed on run 47415088159. Individual test
    counts were not inspected (CI logs need an authenticated `gh`).
  - `engine/review_pilot/worker`: Redis Streams consumer (`review-pilot worker`). Engine suite: 78 passing.
  - `eval/`: harness, `freeze.py`, three synthetic fixtures. Eval tests: 8 passing.
  - `deploy/`: docker compose (redis, gateway, api, worker), Dockerfiles, `.env.example`. Not run
    locally (no Docker on the dev machine); CI validates `docker compose config`.
  - `.github/workflows/ci.yml`: python, node, java, compose jobs � all green on the first run.
- **Day 4** — console (Next.js) — not started.

## TODO (needs a tool, credential or decision)

- [ ] **Java toolchain locally**: install a JDK 21 + Maven to run `make test-gateway` before pushing;
      until then gateway changes are verified only by CI.
- [ ] **Docker locally**: `docker compose ... up --build` has not been run end to end.
- [ ] **Eval corpus**: curate the 47 real PRs described in the README and freeze them with
      `GITHUB_TOKEN=... python eval/freeze.py <urls> --with-files`. Requires a GitHub token and human
      judgement on which PRs qualify.
- [ ] **Real eval run**: needs `ANTHROPIC_API_KEY` or `OPENAI_API_KEY`. No evaluation numbers have
      been produced or published yet; the synthetic smoke run is not a result.
- [ ] **LLM-judge matching** for recall (README methodology) is not implemented; the harness reports
      location-only recall and says so in every results file (`"judge": null`).
- [ ] **Single-agent JSON-mode baseline** from the README is not implemented; the harness offers a
      `no-repair` ablation instead.
- [ ] **API ↔ worker**: the FastAPI job store is in-process; reviews started by webhooks run in the
      worker and land in Redis (`review:result:*`, `review-events:*`) but the API does not read them yet.
- [ ] **Postgres**: data model in the README (jobs, findings, repos, node runs) and the LangGraph
      Postgres checkpointer are not wired; the gateway repo registry is in-memory.
- [ ] **Rate limiter** is per gateway instance (in-memory token bucket); move to Redis if the
      gateway is scaled horizontally.
- [ ] **Ruff config**: the engine has no `[tool.ruff.lint] select`; a broad user-level config flags
      ~20 pre-existing style issues. CI only enforces `E9,F` for now.
- [ ] **GitHub CLI auth** on the dev machine (`gh auth login`) would let the scheduled build read CI
      logs directly; it currently uses the public API.
