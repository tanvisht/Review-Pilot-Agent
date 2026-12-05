"use client";

import { useEffect, useState } from "react";
import { engine } from "@/lib/api";
import type { EngineHealth } from "@/lib/types";

/** Small header pill: is the engine API reachable, and with which LLM provider? */
export function EngineStatus() {
  const [health, setHealth] = useState<EngineHealth | null | "down">(null);

  useEffect(() => {
    let alive = true;
    const check = () =>
      engine
        .health()
        .then((h) => alive && setHealth(h))
        .catch(() => alive && setHealth("down"));
    check();
    const t = setInterval(check, 30_000);
    return () => {
      alive = false;
      clearInterval(t);
    };
  }, []);

  if (health === null) {
    return (
      <span className="pill" aria-live="polite">
        <span className="dot" /> engine
      </span>
    );
  }
  if (health === "down") {
    return (
      <span className="pill" title="The engine API is not reachable" aria-live="polite">
        <span className="dot dot-bad" /> engine offline
      </span>
    );
  }
  return (
    <span className="pill" title={`engine ${health.version} · scm ${health.scm}`} aria-live="polite">
      <span className="dot dot-ok" /> {health.provider}
      {health.write_enabled ? " · write" : " · dry-run"}
    </span>
  );
}
