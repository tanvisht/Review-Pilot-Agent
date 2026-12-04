"""Freeze a real GitHub pull request into an eval fixture.

    GITHUB_TOKEN=... python eval/freeze.py https://github.com/<owner>/<repo>/pull/<n> [--with-files]

Writes ``eval/fixtures/<owner>__<repo>__<n>/{case.json,pr.diff}`` containing the diff,
the PR's inline review comments from humans (bots are excluded) as ``human_comments``,
and the timestamps needed for the turnaround baseline (PR opened, first human review).
``--with-files`` also stores the changed files at the base SHA for retrieval context.

Curating which PRs go into the corpus (merged, >=1 substantive human comment) is a
human decision; this script only makes a chosen PR reproducible offline.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

import httpx

HERE = Path(__file__).resolve().parent
PR_URL = re.compile(r"^https?://github\.com/([\w.-]+)/([\w.-]+)/pull/(\d+)")
API = "https://api.github.com"


def _is_human(user: dict | None) -> bool:
    return bool(user) and user.get("type") != "Bot" and not user.get("login", "").endswith("[bot]")


def _pages(client: httpx.Client, url: str, limit: int = 10) -> list[dict]:
    out: list[dict] = []
    for _ in range(limit):
        r = client.get(url)
        r.raise_for_status()
        out.extend(r.json())
        nxt = r.links.get("next", {}).get("url")
        if not nxt:
            break
        url = nxt
    return out


def freeze(pr_url: str, out_root: Path, client: httpx.Client, with_files: bool = False) -> Path:
    m = PR_URL.match(pr_url.strip())
    if not m:
        raise ValueError(f"not a PR URL: {pr_url}")
    owner, repo, n = m.group(1), m.group(2), int(m.group(3))
    base = f"{API}/repos/{owner}/{repo}/pulls/{n}"

    pr = client.get(base).raise_for_status().json()
    diff = client.get(base, headers={"Accept": "application/vnd.github.v3.diff"}).raise_for_status().text
    comments = _pages(client, f"{base}/comments?per_page=100")
    reviews = _pages(client, f"{base}/reviews?per_page=100")
    author = (pr.get("user") or {}).get("login")

    humans = [
        {"path": c["path"], "line": c.get("line") or c.get("original_line"), "body": c.get("body", ""),
         "author": c["user"]["login"], "created_at": c.get("created_at")}
        for c in comments
        if _is_human(c.get("user")) and c["user"].get("login") != author and (c.get("line") or c.get("original_line"))
        and c.get("in_reply_to_id") is None
    ]
    review_times = sorted(r["submitted_at"] for r in reviews
                          if _is_human(r.get("user")) and r["user"].get("login") != author and r.get("submitted_at"))

    files: dict[str, str] = {}
    if with_files:
        for f in _pages(client, f"{base}/files?per_page=100"):
            if f.get("status") == "added":
                continue
            r = client.get(f"{API}/repos/{owner}/{repo}/contents/{f['filename']}",
                           params={"ref": pr["base"]["sha"]}, headers={"Accept": "application/vnd.github.raw+json"})
            if r.status_code == 200:
                files[f["filename"]] = r.text

    case_id = f"{owner}__{repo}__{n}"
    d = out_root / case_id
    d.mkdir(parents=True, exist_ok=True)
    (d / "pr.diff").write_text(diff, encoding="utf-8", newline="\n")
    meta = {
        "id": case_id, "source": "github", "url": pr.get("html_url", pr_url), "title": pr.get("title", ""),
        "language": "", "base_sha": pr["base"]["sha"], "head_sha": pr["head"]["sha"],
        "opened_at": pr.get("created_at"), "first_human_review_at": review_times[0] if review_times else None,
        "merged": bool(pr.get("merged_at")), "human_comments": humans, "diff_file": "pr.diff",
    }
    if files:
        meta["files"] = files
    (d / "case.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8", newline="\n")
    return d


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="freeze")
    p.add_argument("pr_urls", nargs="+")
    p.add_argument("--out", type=Path, default=HERE / "fixtures")
    p.add_argument("--with-files", action="store_true")
    args = p.parse_args(argv)
    headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
    if os.environ.get("GITHUB_TOKEN"):
        headers["Authorization"] = f"Bearer {os.environ['GITHUB_TOKEN']}"
    with httpx.Client(headers=headers, timeout=30, follow_redirects=True) as client:
        for url in args.pr_urls:
            path = freeze(url, args.out, client, with_files=args.with_files)
            print(f"froze {url} -> {path}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
