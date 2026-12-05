// The LangGraph review graph from engine/review_pilot/graph/builder.py, drawn as a snake:
// row 1 left->right, row 2 right->left, the repair loop under validate.

type Box = { id: string; x: number; y: number; sub: string; hot?: boolean };

const W = 184;
const H = 58;
const BOXES: Box[] = [
  { id: "fetch_pr", x: 30, y: 40, sub: "MCP: diff + metadata" },
  { id: "triage", x: 262, y: 40, sub: "rules, no LLM" },
  { id: "plan", x: 494, y: 40, sub: "agents per file" },
  { id: "retrieve_context", x: 726, y: 40, sub: "BM25 / LlamaIndex" },
  { id: "crew_review", x: 958, y: 40, sub: "CrewAI specialists", hot: true },
  { id: "validate", x: 958, y: 220, sub: "PydanticAI + line map", hot: true },
  { id: "aggregate", x: 726, y: 220, sub: "dedupe · rank · budget" },
  { id: "human_gate", x: 494, y: 220, sub: "optional HITL" },
  { id: "post_review", x: 262, y: 220, sub: "one review via MCP" },
  { id: "repair", x: 958, y: 360, sub: "bounded re-ask" },
];

function cx(b: Box) {
  return b.x + W / 2;
}
function cy(b: Box) {
  return b.y + H / 2;
}
const by = Object.fromEntries(BOXES.map((b) => [b.id, b])) as Record<string, Box>;

function hArrow(from: string, to: string) {
  const a = by[from];
  const b = by[to];
  const y = cy(a);
  const leftToRight = b.x > a.x;
  const x1 = leftToRight ? a.x + W : a.x;
  const x2 = leftToRight ? b.x - 2 : b.x + W + 2;
  return <path key={`${from}-${to}`} className="edge" d={`M${x1} ${y} H${x2}`} markerEnd="url(#arrow)" />;
}

export function ArchitectureDiagram() {
  const end = { x: 30, y: 220 };
  return (
    <svg className="diagram" viewBox="0 0 1172 450" role="img" aria-labelledby="arch-title arch-desc">
      <title id="arch-title">Review graph</title>
      <desc id="arch-desc">
        fetch_pr, triage, plan, retrieve_context and crew_review run in sequence; findings are validated and invalid ones are
        sent to a bounded repair loop; valid findings are aggregated, optionally approved by a human, and posted as one review.
        Triage can skip the PR and dry runs end after aggregate.
      </desc>
      <defs>
        <marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
          <path d="M0 0 L10 5 L0 10 z" fill="rgba(255,255,255,0.7)" />
        </marker>
      </defs>

      {hArrow("fetch_pr", "triage")}
      {hArrow("triage", "plan")}
      {hArrow("plan", "retrieve_context")}
      {hArrow("retrieve_context", "crew_review")}
      <path className="edge" d={`M${cx(by.crew_review)} ${by.crew_review.y + H} V${by.validate.y - 2}`} markerEnd="url(#arrow)" />
      {hArrow("validate", "aggregate")}
      {hArrow("aggregate", "human_gate")}
      {hArrow("human_gate", "post_review")}
      <path className="edge" d={`M${by.post_review.x} ${cy(by.post_review)} H${end.x + W + 2}`} markerEnd="url(#arrow)" />

      {/* repair loop */}
      <path className="edge" d={`M${cx(by.validate) - 30} ${by.validate.y + H} V${by.repair.y - 2}`} markerEnd="url(#arrow)" />
      <path className="edge" d={`M${cx(by.repair) + 30} ${by.repair.y} V${by.validate.y + H + 2}`} markerEnd="url(#arrow)" />
      <text className="lbl" x={cx(by.validate) - 120} y={by.validate.y + H + 46}>
        invalid
      </text>
      <text className="lbl" x={cx(by.validate) + 40} y={by.validate.y + H + 46}>
        retry ≤ 2
      </text>

      {/* skip and dry-run exits */}
      <path className="edge-dash" d={`M${cx(by.triage)} ${by.triage.y + H} V160 H${cx(end as Box)} V${end.y - 2}`} markerEnd="url(#arrow)" />
      <text className="lbl" x={cx(by.triage) - 150} y={152}>
        skip: nothing reviewable
      </text>
      <path className="edge-dash" d={`M${cx(by.aggregate)} ${by.aggregate.y + H} V318 H${cx(end as Box)} V${end.y + H + 2}`} markerEnd="url(#arrow)" />
      <text className="lbl" x={cx(by.aggregate) - 220} y={336}>
        dry run: render in console, post nothing
      </text>

      {BOXES.map((b) => (
        <g key={b.id}>
          <rect className={b.hot ? "box box-hot" : "box"} x={b.x} y={b.y} width={W} height={H} />
          <text className={b.hot ? "t t-hot" : "t"} x={b.x + 14} y={b.y + 25}>
            {b.id}
          </text>
          <text className={b.hot ? "s s-hot" : "s"} x={b.x + 14} y={b.y + 44}>
            {b.sub}
          </text>
        </g>
      ))}
      <g>
        <rect className="box" x={end.x} y={end.y} width={W} height={H} rx={29} />
        <text className="t" x={end.x + W / 2} y={end.y + 34} textAnchor="middle">
          END
        </text>
      </g>
    </svg>
  );
}
