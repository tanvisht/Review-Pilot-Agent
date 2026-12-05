// Static, clearly-labelled mockup of the Review page built from the same components the live page uses.
// The finding below is an invented example for illustration, not output from a real run.

import { indexDiff } from "@/lib/diff";
import { applyEvent, initialPipeline } from "@/lib/pipeline";
import type { EngineEvent, Finding } from "@/lib/types";
import { FindingCard } from "./FindingsView";
import { PipelineView } from "./PipelineView";

const SAMPLE_DIFF = `diff --git a/api/orders.py b/api/orders.py
--- a/api/orders.py
+++ b/api/orders.py
@@ -38,3 +38,4 @@ def list_orders(request):
     customer = request.args.get("customer")
-    rows = db.execute("SELECT * FROM orders WHERE customer = %s", (customer,))
+    sql = f"SELECT * FROM orders WHERE customer = '{customer}'"
+    rows = db.execute(sql)
     return jsonify(rows)
`;

const SAMPLE_FINDING: Finding = {
  agent: "security",
  path: "api/orders.py",
  line: 39,
  end_line: 40,
  severity: "blocker",
  confidence: 0.9,
  title: "SQL built from request input",
  rationale: "customer comes straight from the query string and is interpolated into the statement; the previous version used a bound parameter.",
  suggestion: 'rows = db.execute("SELECT * FROM orders WHERE customer = %s", (customer,))',
};

const NODES = ["fetch_pr", "triage", "plan", "retrieve_context", "crew_review", "validate"];
const SAMPLE_EVENTS: EngineEvent[] = [
  ...NODES.flatMap((node, i): EngineEvent[] => [
    { seq: i * 2, ts: 0, type: "node", node, status: "start" },
    { seq: i * 2 + 1, ts: 0, type: "node", node, status: "end", ms: 0 },
  ]),
  { seq: 99, ts: 0, type: "node", node: "aggregate", status: "start" },
];

export function ProductMockup() {
  const state = SAMPLE_EVENTS.reduce(applyEvent, initialPipeline());
  const diff = indexDiff(SAMPLE_DIFF);
  return (
    <div className="mock" aria-label="Illustrative mockup of the review console">
      <div className="mock-bar">
        <span className="lights" style={{ display: "flex", gap: 6 }}>
          <i style={{ width: 9, height: 9, borderRadius: "50%", border: "1px solid var(--line-strong)", display: "block" }} />
          <i style={{ width: 9, height: 9, borderRadius: "50%", border: "1px solid var(--line-strong)", display: "block" }} />
          <i style={{ width: 9, height: 9, borderRadius: "50%", border: "1px solid var(--line-strong)", display: "block" }} />
        </span>
        <span>localhost:3000/review</span>
        <span className="pill" style={{ marginLeft: "auto" }}>
          illustrative
        </span>
      </div>
      <div className="cols cols-split">
        <div className="pad-sm" style={{ pointerEvents: "none" }}>
          <PipelineView state={state} showTiming={false} />
        </div>
        <div className="pad-sm">
          <div className="file">
            <div className="file-head">
              <span className="dot" style={{ background: "var(--blocker)" }} />
              api/orders.py
            </div>
            <FindingCard f={SAMPLE_FINDING} diff={diff} />
          </div>
        </div>
      </div>
    </div>
  );
}
