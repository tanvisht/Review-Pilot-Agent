"""Review Pilot exposed as an MCP server, so any MCP client (Claude Desktop,
Claude Code, ...) can call it as a tool.

Tools:
  review_pull_request(pr_url, post=False)  -> markdown review + JSON
  review_diff(diff, title)                 -> markdown review + JSON (no GitHub needed)
"""

from __future__ import annotations

import json

try:  # MCP Python SDK >= 2
    from mcp.server.mcpserver import MCPServer as _Server
except ImportError:  # pragma: no cover - SDK 1.x
    from mcp.server.fastmcp import FastMCP as _Server

from review_pilot.schemas.models import ReviewResult
from review_pilot.service import review_diff as _review_diff
from review_pilot.service import review_pull_request as _review_pr
from review_pilot.settings import Settings


def _render(result: ReviewResult) -> str:
    payload = result.model_dump(mode="json", exclude={"dropped"})
    return result.to_markdown() + "\n```json\n" + json.dumps(payload, indent=2) + "\n```\n"


def tool_review_pull_request(pr_url: str, post: bool = False) -> str:
    """Review a GitHub pull request with the multi-agent pipeline.

    Args:
        pr_url: https://github.com/<owner>/<repo>/pull/<n> or owner/repo#n
        post: post the review to GitHub (requires REVIEW_PILOT_ALLOW_WRITE=1 on the server)
    """
    return _render(_review_pr(pr_url, Settings.from_env(), dry_run=not post))


def tool_review_diff(diff: str, title: str = "Pasted diff") -> str:
    """Review a raw unified diff (e.g. output of `git diff`). Nothing is posted anywhere.

    Args:
        diff: unified diff text
        title: short description of the change
    """
    return _render(_review_diff(diff, Settings.from_env(), title=title))


def build_server() -> _Server:
    server = _Server("review-pilot", instructions=(
        "Multi-agent code reviewer. Use review_diff for local changes and review_pull_request for GitHub PRs. "
        "Findings are validated against the diff; nothing is posted unless post=true and the server allows it."))
    server.tool(name="review_pull_request")(tool_review_pull_request)
    server.tool(name="review_diff")(tool_review_diff)
    return server


def main() -> None:
    build_server().run()


if __name__ == "__main__":
    main()
