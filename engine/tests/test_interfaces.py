"""API (SSE), CLI and MCP server surfaces."""

import json
import sys

import pytest
from fastapi.testclient import TestClient

from review_pilot.api.app import create_app
from review_pilot.cli import main as cli_main
from review_pilot.settings import Settings


@pytest.fixture(autouse=True)
def offline_env(monkeypatch):
    for k in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "LLM_PROVIDER", "GITHUB_MCP_COMMAND"):
        monkeypatch.delenv(k, raising=False)


def client(**settings_kw):
    app = create_app(lambda: Settings(llm_provider="heuristic", **settings_kw), run_inline=True)
    return TestClient(app)


def parse_sse(text: str) -> list[dict]:
    return [json.loads(line[6:]) for line in text.splitlines() if line.startswith("data: ")]


# ---------- API ----------

def test_health():
    r = client().get("/health")
    assert r.json()["provider"] == "heuristic" and r.json()["write_enabled"] is False


def test_diff_review_job_and_sse_replay(sample_diff_text):
    c = client()
    r = c.post("/api/reviews/diff", json={"diff": sample_diff_text, "title": "sessions"})
    assert r.status_code == 202
    job_id = r.json()["job_id"]

    job = c.get(f"/api/reviews/{job_id}").json()
    assert job["status"] == "done"
    assert job["result"]["verdict"] == "REQUEST_CHANGES" and job["result"]["findings"]

    events = parse_sse(c.get(f"/api/reviews/{job_id}/events").text)
    assert [e["seq"] for e in events] == list(range(len(events)))
    ended = [e["node"] for e in events if e["type"] == "node" and e["status"] == "end"]
    assert ended[0] == "fetch_pr" and ended[-1] == "aggregate"
    assert events[-1] == {**events[-1], "type": "status", "status": "done"}


def test_pr_review_rejects_bad_url_and_unauthorised_post():
    c = client()
    assert c.post("/api/reviews/pr", json={"pr_url": "not a url"}).status_code == 422
    r = c.post("/api/reviews/pr", json={"pr_url": "acme/shop#1", "post": True})
    assert r.status_code == 403


def test_failed_job_reports_error(monkeypatch):
    import review_pilot.api.app as app_mod

    def boom(*a, **k):
        raise RuntimeError("github unreachable")

    monkeypatch.setattr(app_mod, "review_pull_request", boom)
    c = client()
    job_id = c.post("/api/reviews/pr", json={"pr_url": "acme/shop#1"}).json()["job_id"]
    job = c.get(f"/api/reviews/{job_id}").json()
    assert job["status"] == "failed" and "github unreachable" in job["error"]


def test_unknown_job_404():
    c = client()
    assert c.get("/api/reviews/nope").status_code == 404
    assert c.get("/api/reviews/nope/events").status_code == 404


# ---------- CLI ----------

def test_cli_diff_json_and_exit_code(tmp_path, sample_diff_text, capsys):
    f = tmp_path / "x.diff"
    f.write_text(sample_diff_text, encoding="utf-8")
    code = cli_main(["diff", str(f), "--json"])
    out = json.loads(capsys.readouterr().out)
    assert code == 1 and out["verdict"] == "REQUEST_CHANGES"


def test_cli_clean_diff_exits_zero(tmp_path, capsys):
    f = tmp_path / "ok.diff"
    f.write_text("--- a/a.py\n+++ b/a.py\n@@ -1 +1 @@\n-x = 1\n+x = 2\n", encoding="utf-8")
    assert cli_main(["diff", str(f)]) == 0
    assert "No issues found" in capsys.readouterr().out


# ---------- MCP ----------

def test_mcp_server_registers_tools():
    import asyncio

    from review_pilot.mcp_server.server import build_server

    tools = asyncio.run(build_server().list_tools())
    names = {t.name for t in tools}
    assert names == {"review_pull_request", "review_diff"}
    diff_tool = next(t for t in tools if t.name == "review_diff")
    schema = getattr(diff_tool, "input_schema", None) or getattr(diff_tool, "inputSchema")
    assert "diff" in schema["required"]


@pytest.mark.timeout(60) if hasattr(pytest.mark, "timeout") else (lambda f: f)
def test_mcp_stdio_roundtrip(sample_diff_text):
    """Spawn the real stdio server and call review_diff through an MCP client session."""
    import asyncio

    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    async def run():
        params = StdioServerParameters(command=sys.executable, args=["-m", "review_pilot.mcp_server.server"],
                                       env={"LLM_PROVIDER": "heuristic", "PYTHONIOENCODING": "utf-8"})
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as s:
                await s.initialize()
                res = await s.call_tool("review_diff", {"diff": sample_diff_text, "title": "roundtrip"})
                return "\n".join(getattr(c, "text", "") for c in res.content)

    text = asyncio.run(run())
    assert "Review Pilot" in text and "SQL built from string interpolation" in text
