"""GitHub access through an MCP server (the ``mcp-github`` Node server in this repo).

The engine is synchronous (LangGraph nodes run in worker threads), so each call
opens a short-lived stdio session on a private event loop. Sessions are cheap
relative to LLM latency; a pooled long-lived session is a later optimisation.
"""

from __future__ import annotations

import asyncio
import json
import os
import shlex

from review_pilot.schemas.models import PullRequest, PullRequestRef, ReviewComment
from review_pilot.scm.github_rest import _comment_payload


class McpToolError(RuntimeError):
    pass


class McpGithubScm:
    def __init__(self, command: str, env: dict[str, str] | None = None):
        parts = shlex.split(command, posix=os.name != "nt")
        self.command, self.args = parts[0], parts[1:]
        self.env = {**os.environ, **(env or {})}

    async def _call(self, tool: str, args: dict) -> str:
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        params = StdioServerParameters(command=self.command, args=self.args, env=self.env)
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                result = await session.call_tool(tool, args)
        text = "\n".join(getattr(c, "text", "") for c in result.content)
        if getattr(result, "is_error", False) or getattr(result, "isError", False):
            raise McpToolError(f"{tool}: {text[:500]}")
        return text

    def call(self, tool: str, args: dict) -> str:
        return asyncio.run(self._call(tool, args))

    @staticmethod
    def _base(ref: PullRequestRef) -> dict:
        return {"owner": ref.owner, "repo": ref.repo, "pull_number": ref.number}

    def get_pull_request(self, ref: PullRequestRef) -> PullRequest:
        d = json.loads(self.call("get_pull_request", self._base(ref)))
        return PullRequest(ref=ref, title=d.get("title", ""), body=d.get("body") or "", author=d.get("author", ""),
                           base_sha=d.get("base_sha", ""), head_sha=d.get("head_sha", ""))

    def get_diff(self, ref: PullRequestRef) -> str:
        return self.call("get_pull_request_diff", self._base(ref))

    def get_file(self, ref: PullRequestRef, path: str, sha: str) -> str | None:
        try:
            return self.call("get_file_contents", {"owner": ref.owner, "repo": ref.repo, "path": path, "ref": sha})
        except McpToolError:
            return None

    def create_review(self, ref: PullRequestRef, head_sha: str, body: str, event: str,
                      comments: list[ReviewComment]) -> str:
        args = {**self._base(ref), "commit_id": head_sha, "body": body, "event": event,
                "comments": [_comment_payload(c) for c in comments]}
        return self.call("create_pull_request_review", args)
