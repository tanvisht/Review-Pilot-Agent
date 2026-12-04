"""StreamWorker against an in-memory Redis double (no server needed)."""

from __future__ import annotations

import json
from collections import defaultdict

import pytest

from review_pilot.cli import main as cli_main
from review_pilot.service import review_diff
from review_pilot.settings import Settings
from review_pilot.worker import StreamWorker


class FakeRedis:
    """Implements just the stream/hash/kv/pubsub calls StreamWorker uses, with Redis semantics."""

    def __init__(self):
        self.streams: dict[str, list[tuple[str, dict]]] = defaultdict(list)
        self.groups: dict[tuple[str, str], dict] = {}
        self.hashes: dict[str, dict[str, int]] = defaultdict(dict)
        self.kv: dict[str, tuple[str, int | None]] = {}
        self.published: list[tuple[str, dict]] = []
        self._seq = 0
        self.clock_ms = 0

    def xadd(self, name, fields):
        self._seq += 1
        msg_id = f"{self._seq}-0"
        self.streams[name].append((msg_id, dict(fields)))
        return msg_id

    def xgroup_create(self, name, groupname, id="$", mkstream=False):
        if (name, groupname) in self.groups:
            raise RuntimeError("BUSYGROUP Consumer Group name already exists")
        self.streams.setdefault(name, [])
        self.groups[(name, groupname)] = {"last": 0, "pending": {}}

    def xreadgroup(self, groupname, consumername, streams, count=None, block=None):
        out = []
        for name in streams:
            g = self.groups[(name, groupname)]
            fresh = [(i, f) for i, f in self.streams[name] if int(i.split("-")[0]) > g["last"]][: count or None]
            for i, _f in fresh:
                g["last"] = int(i.split("-")[0])
                g["pending"][i] = (consumername, self.clock_ms)
            if fresh:
                out.append((name, fresh))
        return out

    def xautoclaim(self, name, groupname, consumername, min_idle_time, start_id="0-0", count=None):
        g = self.groups[(name, groupname)]
        claimed = []
        for i, (_c, since) in list(g["pending"].items()):
            if self.clock_ms - since >= min_idle_time:
                g["pending"][i] = (consumername, self.clock_ms)
                claimed.append((i, dict(next(f for j, f in self.streams[name] if j == i))))
        return ["0-0", claimed[: count or None], []]

    def xack(self, name, groupname, *ids):
        g = self.groups[(name, groupname)]
        return sum(1 for i in ids if g["pending"].pop(i, None) is not None)

    def hincrby(self, name, key, amount=1):
        self.hashes[name][key] = self.hashes[name].get(key, 0) + amount
        return self.hashes[name][key]

    def hdel(self, name, *keys):
        for k in keys:
            self.hashes[name].pop(k, None)

    def set(self, name, value, ex=None):
        self.kv[name] = (value, ex)

    def publish(self, channel, message):
        self.published.append((channel, json.loads(message)))
        return 0

    def pending(self, stream="review-jobs", group="engine"):
        return self.groups[(stream, group)]["pending"]


def job(delivery="d-1", url="https://github.com/acme/widgets/pull/7"):
    return {"delivery_id": delivery, "repository": "acme/widgets", "pr_number": "7", "pr_url": url,
            "head_sha": "abc123", "action": "opened", "received_at": "2026-01-01T00:00:00Z"}


@pytest.fixture
def redis():
    return FakeRedis()


def make_worker(redis, run_review, **kw):
    w = StreamWorker(redis, run_review, consumer="w1", block_ms=0, **kw)
    w.ensure_group()
    return w


def test_ensure_group_is_idempotent(redis):
    w = make_worker(redis, lambda url, emit: None)
    w.ensure_group()  # BUSYGROUP swallowed


def test_processes_and_acks_a_job_end_to_end(redis, sample_diff_text):
    seen = []

    def run_review(url, emit):
        seen.append(url)
        return review_diff(sample_diff_text, Settings(llm_provider="heuristic"), emit=emit)

    w = make_worker(redis, run_review)
    redis.xadd("review-jobs", job())
    assert w.run_once() == 1

    assert seen == ["https://github.com/acme/widgets/pull/7"]
    assert redis.pending() == {}
    stored, ttl = redis.kv["review:result:d-1"]
    assert ttl == 7 * 24 * 3600
    assert json.loads(stored)["status"] in {"dry_run", "skipped"}
    channels = {c for c, _ in redis.published}
    assert channels == {"review-events:d-1"}
    statuses = [e["status"] for _, e in redis.published if e.get("type") == "status"]
    assert statuses[0] == "running" and statuses[-1] == "done"
    assert any(e.get("type") == "node" for _, e in redis.published)
    assert redis.hashes["review-jobs:attempts"] == {}


def test_failure_leaves_entry_pending_then_reclaims_and_dead_letters(redis):
    calls = []

    def boom(url, emit):
        calls.append(url)
        raise TimeoutError("llm timed out")

    w = make_worker(redis, boom, claim_idle_ms=1000, max_deliveries=2)
    msg = redis.xadd("review-jobs", job("d-2"))

    assert w.run_once() == 1
    assert msg in redis.pending(), "failed job must stay pending for redelivery"

    redis.clock_ms += 500  # not idle long enough to reclaim; nothing new to read either
    assert w.run_once() == 0

    redis.clock_ms += 1000
    assert w.run_once() == 1  # reclaimed, fails again, hits max_deliveries
    assert len(calls) == 2
    assert redis.pending() == {}
    dead = redis.streams["review-jobs:dead"]
    assert len(dead) == 1 and dead[0][1]["source_id"] == msg and "TimeoutError" in dead[0][1]["reason"]
    assert any(e.get("status") == "failed" for _, e in redis.published)


def test_entry_without_pr_url_is_dead_lettered_immediately(redis):
    w = make_worker(redis, lambda url, emit: pytest.fail("must not run"))
    redis.xadd("review-jobs", {"delivery_id": "d-3"})
    w.run_once()
    assert redis.pending() == {}
    assert redis.streams["review-jobs:dead"][0][1]["reason"] == "missing pr_url"


def test_publish_failures_do_not_fail_the_review(redis, sample_diff_text):
    def broken_publish(channel, message):
        raise ConnectionError("pubsub down")

    redis.publish = broken_publish
    w = make_worker(redis, lambda url, emit: review_diff(sample_diff_text, Settings(llm_provider="heuristic"),
                                                         emit=emit))
    redis.xadd("review-jobs", job("d-4"))
    w.run_once()
    assert "review:result:d-4" in redis.kv
    assert redis.pending() == {}


def test_cli_worker_wires_url_and_stream(monkeypatch):
    captured = {}

    class Stub:
        @classmethod
        def from_url(cls, url, **kw):
            captured.update(url=url, **kw)
            return cls()

        def run_forever(self):
            captured["ran"] = True

    import review_pilot.worker as worker_mod

    monkeypatch.setattr(worker_mod, "StreamWorker", Stub)
    monkeypatch.setenv("REDIS_URL", "redis://cache:6379/2")
    assert cli_main(["worker", "--stream", "jobs-x"]) == 0
    assert captured == {"url": "redis://cache:6379/2", "stream": "jobs-x", "ran": True}
