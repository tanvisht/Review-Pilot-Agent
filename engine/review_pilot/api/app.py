"""HTTP API: start reviews, stream progress over SSE, fetch results."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from typing import Callable

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from review_pilot import __version__
from review_pilot.api.jobs import Job, JobStore
from review_pilot.scm.base import parse_pr_ref
from review_pilot.service import review_diff, review_pull_request
from review_pilot.settings import Settings

log = logging.getLogger(__name__)

MAX_DIFF_BYTES = 1_000_000


class PrReviewRequest(BaseModel):
    pr_url: str
    post: bool = False
    github_token: str | None = Field(default=None, description="Optional per-request token; never stored")


class DiffReviewRequest(BaseModel):
    diff: str = Field(min_length=1)
    title: str = "Pasted diff"


def create_app(settings_factory: Callable[[], Settings] = Settings.from_env, run_inline: bool = False) -> FastAPI:
    app = FastAPI(title="Review Pilot", version=__version__)
    origins = [o for o in os.environ.get("CORS_ORIGINS", "http://localhost:3000").split(",") if o]
    app.add_middleware(CORSMiddleware, allow_origins=origins, allow_methods=["*"], allow_headers=["*"])
    store = JobStore()
    app.state.jobs = store

    async def _execute(job: Job, fn: Callable[[], object]) -> None:
        job.status = "running"
        job.publish({"type": "status", "status": "running"})
        try:
            result = await asyncio.to_thread(fn)
            job.result = result.model_dump(mode="json")  # type: ignore[attr-defined]
            job.status = "done"
        except Exception as exc:
            log.exception("job %s failed", job.id)
            job.error = f"{type(exc).__name__}: {exc}"
            job.status = "failed"
        job.finished_at = time.time()
        job.publish({"type": "status", "status": job.status, "error": job.error})

    async def _start(job: Job, fn) -> None:
        if run_inline:
            await _execute(job, fn)
        else:
            asyncio.get_running_loop().create_task(_execute(job, fn))

    @app.get("/health")
    def health():
        s = settings_factory()
        return {"status": "ok", "version": __version__, "provider": s.llm_provider,
                "write_enabled": s.allow_write, "scm": "mcp" if s.github_mcp_command else "rest"}

    @app.post("/api/reviews/pr", status_code=202)
    async def start_pr_review(req: PrReviewRequest):
        try:
            ref = parse_pr_ref(req.pr_url)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        settings = settings_factory()
        if req.github_token:
            settings = settings.model_copy(update={"github_token": req.github_token})
        if req.post and not settings.allow_write:
            raise HTTPException(403, "posting is disabled on this server (REVIEW_PILOT_ALLOW_WRITE=0)")
        job = store.create("pr", ref.slug)
        await _start(job, lambda: review_pull_request(ref, settings, dry_run=not req.post, emit=job.publish))
        return {"job_id": job.id, "events": f"/api/reviews/{job.id}/events"}

    @app.post("/api/reviews/diff", status_code=202)
    async def start_diff_review(req: DiffReviewRequest):
        if len(req.diff.encode()) > MAX_DIFF_BYTES:
            raise HTTPException(413, "diff too large")
        settings = settings_factory()
        job = store.create("diff", req.title)
        await _start(job, lambda: review_diff(req.diff, settings, title=req.title, emit=job.publish))
        return {"job_id": job.id, "events": f"/api/reviews/{job.id}/events"}

    @app.get("/api/reviews")
    def list_reviews():
        return [j.public() | {"result": None} for j in store.list()]

    @app.get("/api/reviews/{job_id}")
    def get_review(job_id: str):
        job = store.get(job_id)
        if not job:
            raise HTTPException(404, "unknown job")
        return job.public()

    @app.get("/api/reviews/{job_id}/events")
    async def review_events(job_id: str, request: Request):
        job = store.get(job_id)
        if not job:
            raise HTTPException(404, "unknown job")

        async def stream():
            backlog, q = job.subscribe(asyncio.get_running_loop())
            try:
                for ev in backlog:
                    yield _sse(ev)
                if job.terminal:
                    return
                while True:
                    if await request.is_disconnected():
                        return
                    try:
                        ev = await asyncio.wait_for(q.get(), timeout=15)
                    except asyncio.TimeoutError:
                        yield ": keep-alive\n\n"
                        continue
                    yield _sse(ev)
                    if ev.get("type") == "status" and ev.get("status") in ("done", "failed"):
                        return
            finally:
                job.unsubscribe(q)

        return StreamingResponse(stream(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    return app


def _sse(ev: dict) -> str:
    return f"id: {ev.get('seq', '')}\nevent: {ev.get('type', 'message')}\ndata: {json.dumps(ev, default=str)}\n\n"
