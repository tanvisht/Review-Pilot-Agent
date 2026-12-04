"""In-process job registry with replayable event streams.

Single-process by design for local use and the demo. The production topology in
the README replaces this with Redis Streams (jobs) + pub/sub (events) behind the
same interface.
"""

from __future__ import annotations

import asyncio
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Literal

Status = Literal["queued", "running", "done", "failed"]


@dataclass
class Job:
    id: str
    kind: str
    target: str
    status: Status = "queued"
    created_at: float = field(default_factory=time.time)
    finished_at: float | None = None
    events: list[dict] = field(default_factory=list)
    result: dict | None = None
    error: str | None = None
    _subscribers: list[tuple[asyncio.AbstractEventLoop, asyncio.Queue]] = field(default_factory=list, repr=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def publish(self, event: dict) -> None:
        event = {"seq": len(self.events), "ts": round(time.time(), 3), **event}
        with self._lock:
            self.events.append(event)
            subs = list(self._subscribers)
        for loop, q in subs:
            loop.call_soon_threadsafe(q.put_nowait, event)

    def subscribe(self, loop: asyncio.AbstractEventLoop) -> tuple[list[dict], asyncio.Queue]:
        q: asyncio.Queue = asyncio.Queue()
        with self._lock:
            backlog = list(self.events)
            self._subscribers.append((loop, q))
        return backlog, q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        with self._lock:
            self._subscribers = [(lp, qq) for lp, qq in self._subscribers if qq is not q]

    @property
    def terminal(self) -> bool:
        return self.status in ("done", "failed")

    def public(self) -> dict[str, Any]:
        return {"id": self.id, "kind": self.kind, "target": self.target, "status": self.status,
                "created_at": self.created_at, "finished_at": self.finished_at, "error": self.error,
                "result": self.result, "events": len(self.events)}


class JobStore:
    def __init__(self, max_jobs: int = 200):
        self._jobs: dict[str, Job] = {}
        self._lock = threading.Lock()
        self.max_jobs = max_jobs

    def create(self, kind: str, target: str) -> Job:
        job = Job(id=uuid.uuid4().hex[:12], kind=kind, target=target)
        with self._lock:
            self._jobs[job.id] = job
            if len(self._jobs) > self.max_jobs:
                oldest = sorted(self._jobs.values(), key=lambda j: j.created_at)[: len(self._jobs) - self.max_jobs]
                for j in oldest:
                    self._jobs.pop(j.id, None)
        return job

    def get(self, job_id: str) -> Job | None:
        return self._jobs.get(job_id)

    def list(self) -> list[Job]:
        return sorted(self._jobs.values(), key=lambda j: -j.created_at)
