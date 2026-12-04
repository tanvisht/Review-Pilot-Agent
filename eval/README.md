# Evaluation harness

Replays frozen pull requests through the review engine and scores the output. Everything runs
offline once fixtures are frozen.

```bash
cd engine && pip install -e ".[dev]" && cd ..
python eval/harness.py --provider heuristic --no-write     # smoke run, prints aggregate metrics
python eval/harness.py --provider anthropic --model <id>   # real run, writes eval/results/*.json
python eval/harness.py --config no-repair                  # ablation: repair loop disabled
make eval                                                  # same as the default real run
```

## Fixture format

`eval/fixtures/<case-id>/case.json` + `pr.diff`:

| field | meaning |
|---|---|
| `id` | case id (directory name) |
| `source` | `github` (frozen real PR) or `synthetic` (hand-written smoke case) |
| `title`, `language` | metadata |
| `human_comments[]` | `{path, line, body}` reference review comments (RIGHT-side lines) |
| `files` | optional `{path: content}` at base SHA, used for retrieval context |
| `opened_at`, `first_human_review_at` | optional ISO timestamps for the turnaround baseline |

Freeze a real PR (needs network; a token avoids the 60 req/h anonymous limit):

```bash
GITHUB_TOKEN=... python eval/freeze.py https://github.com/<owner>/<repo>/pull/<n> --with-files
```

`freeze.py` keeps top-level inline comments from humans other than the PR author (bots and
replies are dropped) and records the first human review time.

## Metrics

| metric | definition |
|---|---|
| `invalid_rate_before_repair` | candidate findings failing structural or semantic validation ÷ all candidates |
| `invalid_rate_after_repair` | the same after the bounded repair loop |
| `location_recall` | human comments with a finding on the same path within ±`window` lines (greedy 1:1). A location-only upper bound: the LLM-judge agreement step from the main README is not implemented yet. |
| `findings_per_pr`, `engine_seconds_median` | output volume and wall-clock engine time |
| `human_first_review_hours_median` | from fixtures that carry both timestamps |

## Status

- The three committed fixtures are **synthetic** smoke cases. Any numbers they produce say only
  that the pipeline runs end to end; they are not results.
- The 47-PR corpus described in the main README has not been collected yet. Results files are
  written to `eval/results/` with git SHA, engine version, provider, model and config; headline
  numbers should only ever be quoted from a committed results file produced by a real run.
