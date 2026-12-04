"""Redis Streams consumer: the other half of the Java gateway.

The gateway ``XADD``s one entry per accepted webhook to ``review-jobs``; workers in
consumer group ``engine`` read with ``XREADGROUP``, run the review graph, store the
result, and ``XACK``. Entries left pending by a crashed worker are reclaimed with
``XAUTOCLAIM`` once idle; after ``max_deliveries`` failed attempts an entry is moved
to a dead-letter stream so one poison job cannot wedge the queue.

Progress events are ``PUBLISH``ed on ``review-events:<delivery_id>`` and the final
result is stored at ``review:result:<delivery_id>`` (JSON, 7-day TTL).
"""

from __future__ import annotations

import json
import logging
import os
import socket
import threading
import time
from collections.abc import Callable
from typing import Any, Protocol

log = logging.getLogger(__name__)

RESULT_TTL_SECONDS = 7 * 24 * 3600


class RedisLike(Protocol):
    def xgroup_create(self, name: str, groupname: str, id: str = "$", mkstream: bool = False) -> Any: ...
    def xreadgroup(self, groupname: str, consumername: str, streams: dict, count: int | None = None,
                   block: int | None = None) -> Any: ...
    def xautoclaim(self, name: str, groupname: str, consumername: str, min_idle_time: int,
                   start_id: str = "0-0", count: int | None = None) -> Any: ...
    def xack(self, name: str, groupname: str, *ids: str) -> Any: ...
    def xadd(self, name: str, fields: dict) -> Any: ...
    def hincrby(self, name: str, key: str, amount: int = 1) -> int: ...
    def hdel(self, name: str, *keys: str) -> Any: ...
    def set(self, name: str, value: str, ex: int | None = None) -> Any: ...
    def publish(self, channel: str, message: str) -> Any: ...


RunReview = Callable[[str, Callable[[dict], None]], Any]


def _default_run_review(pr_url: str, emit: Callable[[dict], None]):
    from review_pilot.service import review_pull_request
    from review_pilot.settings import Settings

    settings = Settings.from_env()
    return review_pull_request(pr_url, settings, dry_run=not settings.allow_write, emit=emit)


class StreamWorker:
    def __init__(self, redis: RedisLike, run_review: RunReview = _default_run_review, *,
                 stream: str = "review-jobs", group: str = "engine", consumer: str | None = None,
                 block_ms: int = 5000, claim_idle_ms: int = 300_000, max_deliveries: int = 3):
        self.redis = redis
        self.run_review = run_review
        self.stream = stream
        self.group = group
        self.consumer = consumer or f"{socket.gethostname()}-{os.getpid()}"
        self.block_ms = block_ms
        self.claim_idle_ms = claim_idle_ms
        self.max_deliveries = max_deliveries
        self.attempts_key = f"{stream}:attempts"
        self.dead_stream = f"{stream}:dead"

    @classmethod
    def from_url(cls, url: str, **kw) -> StreamWorker:
        import redis  # optional dependency: pip install "review-pilot[worker]"

        return cls(redis.Redis.from_url(url, decode_responses=True), **kw)

    def ensure_group(self) -> None:
        try:
            self.redis.xgroup_create(self.stream, self.group, id="0", mkstream=True)
        except Exception as exc:  # BUSYGROUP: the group already exists
            if "BUSYGROUP" not in str(exc):
                raise

    # --- one message -------------------------------------------------------------------------

    def process(self, msg_id: str, fields: dict[str, str]) -> str:
        """Handle one stream entry. Returns 'done', 'failed' (left pending for retry) or 'dead'."""
        delivery = fields.get("delivery_id") or msg_id
        pr_url = fields.get("pr_url")
        channel = f"review-events:{delivery}"

        def emit(ev: dict) -> None:
            try:
                self.redis.publish(channel, json.dumps(ev, default=str))
            except Exception:  # progress is best-effort; never fail a review over it
                log.debug("publish failed", exc_info=True)

        if not pr_url:
            self._dead(msg_id, fields, "missing pr_url")
            return "dead"

        attempt = int(self.redis.hincrby(self.attempts_key, msg_id, 1))
        emit({"type": "status", "status": "running", "attempt": attempt})
        try:
            result = self.run_review(pr_url, emit)
        except Exception as exc:
            log.exception("review of %s failed (attempt %d)", pr_url, attempt)
            emit({"type": "status", "status": "failed", "error": f"{type(exc).__name__}: {exc}"})
            if attempt >= self.max_deliveries:
                self._dead(msg_id, fields, f"{type(exc).__name__}: {exc}")
                return "dead"
            return "failed"

        payload = result.model_dump(mode="json") if hasattr(result, "model_dump") else result
        self.redis.set(f"review:result:{delivery}", json.dumps(payload, default=str), ex=RESULT_TTL_SECONDS)
        emit({"type": "status", "status": "done"})
        self.redis.xack(self.stream, self.group, msg_id)
        self.redis.hdel(self.attempts_key, msg_id)
        return "done"

    def _dead(self, msg_id: str, fields: dict[str, str], reason: str) -> None:
        self.redis.xadd(self.dead_stream, {**fields, "source_id": msg_id, "reason": reason[:500]})
        self.redis.xack(self.stream, self.group, msg_id)
        self.redis.hdel(self.attempts_key, msg_id)

    # --- loop --------------------------------------------------------------------------------

    def _reclaim(self) -> list[tuple[str, dict]]:
        try:
            res = self.redis.xautoclaim(self.stream, self.group, self.consumer, self.claim_idle_ms,
                                        start_id="0-0", count=10)
        except Exception:
            log.debug("xautoclaim unavailable", exc_info=True)
            return []
        # redis-py returns [next_id, [(id, fields), ...], (deleted ids on Redis 7)]
        return [(i, f) for i, f in (res[1] if res and len(res) > 1 else []) if f]

    def run_once(self) -> int:
        batch = self._reclaim()
        if not batch:
            resp = self.redis.xreadgroup(self.group, self.consumer, {self.stream: ">"}, count=1,
                                         block=self.block_ms) or []
            for _stream, entries in resp:
                batch.extend(entries)
        for msg_id, fields in batch:
            self.process(msg_id, fields)
        return len(batch)

    def run_forever(self, stop: threading.Event | None = None) -> None:
        stop = stop or threading.Event()
        self.ensure_group()
        log.info("worker %s consuming %s/%s", self.consumer, self.stream, self.group)
        while not stop.is_set():
            try:
                self.run_once()
            except Exception:
                log.exception("worker loop error; backing off")
                time.sleep(2)
