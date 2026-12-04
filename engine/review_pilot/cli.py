"""review-pilot CLI.

  review-pilot review <pr-url|owner/repo#n> [--post] [--json]
  review-pilot diff [FILE|-] [--json]          # review a local unified diff
  review-pilot serve [--host 0.0.0.0 --port 8000]
  review-pilot mcp                              # stdio MCP server
  review-pilot worker [--redis-url URL]         # consume the gateway's review-jobs stream
"""

from __future__ import annotations

import argparse
import json
import sys

from review_pilot.settings import Settings


def _print(result, as_json: bool) -> None:
    if as_json:
        print(json.dumps(result.model_dump(mode="json"), indent=2))
    else:
        print(result.to_markdown())
        m = result.metrics
        if m:
            print(f"[status={result.status} verdict={result.verdict} candidates={m.get('candidates')} "
                  f"invalid_before={m.get('invalid_before_repair')} invalid_after={m.get('invalid_after_repair')}]")


def _progress(ev: dict) -> None:
    if ev.get("type") == "node" and ev.get("status") == "end":
        print(f"  ✓ {ev['node']:<17} {ev.get('ms', 0):>6} ms  {ev.get('info') or ''}", file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="review-pilot")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("review", help="review a GitHub pull request")
    r.add_argument("pr")
    r.add_argument("--post", action="store_true", help="post the review (needs REVIEW_PILOT_ALLOW_WRITE=1)")
    r.add_argument("--json", action="store_true")
    d = sub.add_parser("diff", help="review a unified diff from a file or stdin")
    d.add_argument("file", nargs="?", default="-")
    d.add_argument("--title", default="Local diff")
    d.add_argument("--json", action="store_true")
    s = sub.add_parser("serve", help="run the HTTP API")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8000)
    sub.add_parser("mcp", help="run as an MCP server over stdio")
    w = sub.add_parser("worker", help="consume review jobs from the Redis stream fed by the gateway")
    w.add_argument("--redis-url", default=None, help="default: $REDIS_URL or redis://localhost:6379")
    w.add_argument("--stream", default=None, help="default: $REVIEW_JOBS_STREAM or review-jobs")
    args = p.parse_args(argv)

    if args.cmd == "review":
        from review_pilot.service import review_pull_request

        result = review_pull_request(args.pr, Settings.from_env(), dry_run=not args.post, emit=_progress)
        _print(result, args.json)
    elif args.cmd == "diff":
        from review_pilot.service import review_diff

        text = sys.stdin.read() if args.file == "-" else open(args.file, encoding="utf-8").read()
        result = review_diff(text, Settings.from_env(), title=args.title, emit=_progress)
        _print(result, args.json)
        return 1 if result.verdict == "REQUEST_CHANGES" else 0
    elif args.cmd == "serve":
        import uvicorn

        from review_pilot.api.app import create_app

        uvicorn.run(create_app(), host=args.host, port=args.port)
    elif args.cmd == "mcp":
        from review_pilot.mcp_server.server import main as mcp_main

        mcp_main()
    elif args.cmd == "worker":
        import logging
        import os

        from review_pilot.worker import StreamWorker

        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
        url = args.redis_url or os.environ.get("REDIS_URL", "redis://localhost:6379")
        stream = args.stream or os.environ.get("REVIEW_JOBS_STREAM", "review-jobs")
        StreamWorker.from_url(url, stream=stream).run_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
