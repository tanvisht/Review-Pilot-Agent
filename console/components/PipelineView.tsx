import { GRAPH_NODES, progress, type PipelineState } from "@/lib/pipeline";

function formatInfo(info: Record<string, unknown> | null): string {
  if (!info) return "";
  return Object.entries(info)
    .filter(([, v]) => v !== null && v !== undefined && v !== "" && !(Array.isArray(v) && v.length === 0))
    .map(([k, v]) => `${k}=${Array.isArray(v) ? v.join(",") : typeof v === "object" ? JSON.stringify(v) : String(v)}`)
    .join("  ");
}

export function PipelineView({ state, showTiming = true }: { state: PipelineState; showTiming?: boolean }) {
  const p = progress(state);
  return (
    <div>
      <div className="row" style={{ justifyContent: "space-between", marginBottom: 10 }}>
        <span className="eyebrow">LangGraph · {state.status}</span>
        <span className="num">
          {p.done}/{p.total}
        </span>
      </div>
      <div className="bar" aria-hidden>
        <i style={{ width: `${(p.done / p.total) * 100}%` }} />
      </div>
      <ol className="pipeline" aria-label="Review graph progress">
        {GRAPH_NODES.map((n) => {
          const v = state.nodes[n.id];
          const info = formatInfo(v.info);
          return (
            <li key={n.id} className="step" data-status={v.status} data-node={n.id}>
              <span className="step-mark" aria-hidden />
              <div>
                <div className="step-name">
                  {n.id}
                  {v.runs > 1 ? <span className="dim"> ×{v.runs}</span> : null}
                  <span className="sr-only"> — {v.status}</span>
                </div>
                <div className="step-detail">{n.detail}</div>
                {v.error ? <div className="step-info error">{v.error}</div> : info ? <div className="step-info">{info}</div> : null}
              </div>
              <span className="step-ms">{v.status === "done" && showTiming ? `${v.ms} ms` : v.status === "running" ? "…" : ""}</span>
            </li>
          );
        })}
      </ol>
    </div>
  );
}
