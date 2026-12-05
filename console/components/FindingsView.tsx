"use client";

import { useMemo, useState } from "react";
import { excerpt, type DiffIndex } from "@/lib/diff";
import { countBySeverity, filterFindings, groupByFile, SEVERITY_ORDER } from "@/lib/findings";
import type { Finding, ReviewResult, Severity } from "@/lib/types";

function DiffExcerpt({ index, f }: { index: DiffIndex; f: Finding }) {
  const lines = excerpt(index, f.path, f.line, f.end_line);
  if (!lines.length) return null;
  const end = f.end_line ?? f.line;
  return (
    <div className="diff" style={{ marginTop: 12 }} aria-label={`diff around ${f.path}:${f.line}`}>
      {lines.map((l, i) => {
        const hit = l.newLine !== null && l.newLine >= f.line && l.newLine <= end;
        return (
          <div key={i} className={`diff-row diff-${l.kind}${hit ? " diff-hit" : ""}`}>
            <span className="ln">{l.newLine ?? ""}</span>
            <span className="sg">{l.kind === "add" ? "+" : l.kind === "del" ? "-" : " "}</span>
            <span>{l.text}</span>
          </div>
        );
      })}
    </div>
  );
}

export function FindingCard({ f, diff }: { f: Finding; diff?: DiffIndex | null }) {
  const span = f.end_line && f.end_line !== f.line ? `${f.line}-${f.end_line}` : `${f.line}`;
  return (
    <article className="finding" data-severity={f.severity}>
      <div className="finding-top">
        <span className={`sev sev-${f.severity}`}>{f.severity}</span>
        <span className="finding-title">{f.title}</span>
      </div>
      <div className="row small mono dim" style={{ marginTop: 6, gap: 14 }}>
        <span>L{span}</span>
        <span>{f.agent}</span>
        <span>conf {f.confidence.toFixed(2)}</span>
      </div>
      <p>{f.rationale}</p>
      {diff ? <DiffExcerpt index={diff} f={f} /> : null}
      {f.suggestion ? (
        <div className="suggestion">
          <div className="panel-head">suggested change</div>
          <pre className="code">{f.suggestion}</pre>
        </div>
      ) : null}
    </article>
  );
}

export function FindingsView({ result, diff }: { result: ReviewResult; diff?: DiffIndex | null }) {
  const [severities, setSeverities] = useState<Set<Severity>>(new Set(SEVERITY_ORDER));
  const [agent, setAgent] = useState<string>("all");
  const counts = countBySeverity(result.findings);
  const agents = useMemo(() => [...new Set(result.findings.map((f) => f.agent))].sort(), [result.findings]);
  const groups = groupByFile(filterFindings(result.findings, severities, agent));

  const toggle = (s: Severity) =>
    setSeverities((prev) => {
      const next = new Set(prev);
      if (next.has(s)) next.delete(s);
      else next.add(s);
      return next;
    });

  return (
    <div>
      <div className="stats" role="group" aria-label="Filter by severity">
        {SEVERITY_ORDER.map((s) => (
          <button
            key={s}
            type="button"
            className="stat"
            onClick={() => toggle(s)}
            aria-pressed={severities.has(s)}
            style={{ background: "none", border: 0, textAlign: "left", cursor: "pointer", opacity: severities.has(s) ? 1 : 0.35 }}
          >
            <b className={`sev-${s}`}>{counts[s]}</b>
            <span className="eyebrow">{s}</span>
          </button>
        ))}
      </div>

      <div className="row" style={{ margin: "18px 0", justifyContent: "space-between" }}>
        <span className="mono small muted">
          {result.status} · verdict {result.verdict}
          {result.partial ? " · partial" : ""}
          {result.dropped.length ? ` · ${result.dropped.length} dropped by validator` : ""}
        </span>
        {agents.length > 1 ? (
          <label className="row small muted">
            agent
            <select className="input" style={{ width: "auto", padding: "6px 10px" }} value={agent} onChange={(e) => setAgent(e.target.value)}>
              <option value="all">all</option>
              {agents.map((a) => (
                <option key={a} value={a}>
                  {a}
                </option>
              ))}
            </select>
          </label>
        ) : null}
      </div>

      {result.summary ? <p className="muted" style={{ marginTop: 0 }}>{result.summary}</p> : null}
      {result.skipped_reason ? <p className="muted">Skipped: {result.skipped_reason}</p> : null}

      {groups.length === 0 ? (
        <div className="empty">{result.findings.length ? "No findings match the filters." : "No findings survived validation."}</div>
      ) : (
        groups.map((g) => (
          <section key={g.path} className="file" aria-label={g.path}>
            <div className="file-head">
              <span className={`dot`} style={{ background: `var(--${g.worst})` }} />
              <span style={{ overflowWrap: "anywhere" }}>{g.path}</span>
              <span className="dim" style={{ marginLeft: "auto" }}>
                {g.findings.length}
              </span>
            </div>
            {g.findings.map((f, i) => (
              <FindingCard key={`${f.line}-${f.agent}-${i}`} f={f} diff={diff} />
            ))}
          </section>
        ))
      )}
    </div>
  );
}
