"use client";

import { useEffect, useReducer } from "react";
import { engine } from "./api";
import { applyEvent, initialPipeline, isTerminal, parseEvent, type PipelineState } from "./pipeline";
import type { EngineEvent } from "./types";

type Action = { kind: "reset" } | { kind: "event"; ev: EngineEvent } | { kind: "error"; message: string };

function reducer(state: PipelineState, action: Action): PipelineState {
  switch (action.kind) {
    case "reset":
      return initialPipeline();
    case "event":
      return applyEvent(state, action.ev);
    case "error":
      return { ...state, status: "failed", error: action.message };
  }
}

const EVENT_TYPES = ["status", "node", "warning", "result"] as const;

/**
 * Subscribes to /api/reviews/:id/events. The engine replays the full backlog on connect and closes the
 * stream once the job is terminal, so we close too (otherwise EventSource would reconnect forever).
 */
export function useReviewStream(jobId: string | null): PipelineState {
  const [state, dispatch] = useReducer(reducer, undefined, initialPipeline);

  useEffect(() => {
    dispatch({ kind: "reset" });
    if (!jobId) return;
    let closed = false;
    let terminal = false;
    dispatch({ kind: "event", ev: { seq: -1, ts: 0, type: "status", status: "queued" } });

    const es = new EventSource(engine.eventsUrl(jobId));
    const close = () => {
      closed = true;
      es.close();
    };

    const onMessage = (e: MessageEvent<string>) => {
      const ev = parseEvent(e.data);
      if (!ev) return;
      dispatch({ kind: "event", ev });
      if (ev.type === "status" && isTerminal(ev.status)) {
        terminal = true;
        close();
        // The result event can be missing for failed jobs or if we joined late; the job record has it.
        engine
          .getReview(jobId)
          .then((job) => {
            if (job.result) dispatch({ kind: "event", ev: { seq: -2, ts: 0, type: "result", result: job.result } });
          })
          .catch(() => undefined);
      }
    };
    for (const t of EVENT_TYPES) es.addEventListener(t, onMessage as EventListener);

    es.onerror = () => {
      if (closed || terminal) return;
      // CLOSED means the server refused the stream (e.g. 404 unknown job); CONNECTING means a retry is underway.
      if (es.readyState === EventSource.CLOSED) {
        engine
          .getReview(jobId)
          .then((job) => {
            if (job.result) dispatch({ kind: "event", ev: { seq: -2, ts: 0, type: "result", result: job.result } });
            dispatch({ kind: "event", ev: { seq: -3, ts: 0, type: "status", status: job.status, error: job.error } });
          })
          .catch((err: Error) => dispatch({ kind: "error", message: err.message }));
      }
    };

    return close;
  }, [jobId]);

  return state;
}
