"use client";

import { useState } from "react";

export const DEMO_SRC = "/demo/review-pilot-demo.webm";

/**
 * The recording is produced by `npm run record-demo` (scripts/record-demo.mjs) against a local stack
 * and is not committed yet. Until it exists, the element fails to load and we show how to make it.
 */
export function DemoVideo() {
  const [missing, setMissing] = useState(false);
  return (
    <div className="video-wrap">
      {!missing ? (
        <video
          controls
          preload="metadata"
          playsInline
          poster="/demo/poster.svg"
          aria-label="Review Pilot demo: reviewing a pull request in the console"
          onError={() => setMissing(true)}
        >
          <source src={DEMO_SRC} type="video/webm" onError={() => setMissing(true)} />
        </video>
      ) : (
        <div className="video-fallback" role="note">
          <div className="play" aria-hidden />
          <div className="h3">Demo recording not published yet</div>
          <p className="muted small" style={{ margin: 0, maxWidth: "52ch" }}>
            Record it locally with the engine running: <span className="mono">cd console &amp;&amp; npm run record-demo</span>. The
            script drives this console with Playwright and writes <span className="mono">public{DEMO_SRC}</span>.
          </p>
        </div>
      )}
    </div>
  );
}
