# console

Next.js front end for Review Pilot: landing page (architecture, demo), **Connect** (register a repo with the
gateway) and **Review a PR** (start a review on the engine and follow it live over SSE).

```bash
npm ci
npm run dev            # http://localhost:3000
npm test               # Vitest: lib, components, recorded-engine contract
npm run typecheck
npm run build && npm start
```

The browser talks to the services directly; both default to allowing `http://localhost:3000` (`CORS_ORIGINS`).

| Variable | Default | Used for |
|---|---|---|
| `NEXT_PUBLIC_ENGINE_URL` | `http://localhost:8000` | `/health`, `/api/reviews/*`, SSE events |
| `NEXT_PUBLIC_GATEWAY_URL` | `http://localhost:8080` | `/api/repos`, webhook URL shown on Connect |

`NEXT_PUBLIC_*` values are inlined at build time, so set them before `npm run build` (the Dockerfile takes
them as build args).

## Trying it without keys

Run the engine with the offline heuristic provider and use **Paste diff → Load sample** on `/review`:

```bash
LLM_PROVIDER=heuristic review-pilot serve --port 8000
```

## Tests

- `tests/pipeline.test.ts` — SSE reducer: ordering, repair loop, replay de-duplication, failure handling.
- `tests/lib.test.ts` — input parsing, ranking/grouping, diff line map, API client error mapping.
- `tests/components.test.tsx` — pipeline and findings rendering, filters, inline diff.
- `tests/contract.test.tsx` — replays `tests/fixtures/engine-events.sample.json`, an event stream recorded from
  the real engine. Regenerate it after changing engine events or the sample diff:
  `python console/scripts/record_engine_events.py` (repo root, engine installed).

## Demo video

The landing page plays `public/demo/review-pilot-demo.webm` when it exists. To record it against a local stack:

```bash
npm i --no-save playwright && npx playwright install chromium
npm run record-demo     # CONSOLE_URL / ENGINE_URL override the defaults
```

The script opens the landing page, reviews the sample diff live, filters findings and visits Connect.
