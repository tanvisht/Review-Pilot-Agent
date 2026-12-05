import type { Finding, Severity } from "./types";

export const SEVERITY_ORDER: Severity[] = ["blocker", "major", "minor", "nit"];
const WEIGHT: Record<Severity, number> = { blocker: 1.0, major: 0.7, minor: 0.4, nit: 0.15 };

/** Same ranking score as Finding.score in the engine. */
export function score(f: Finding): number {
  return Math.round(WEIGHT[f.severity] * f.confidence * 10000) / 10000;
}

export interface FileGroup {
  path: string;
  findings: Finding[];
  worst: Severity;
}

/** Groups by file. Files are ordered by worst severity then by path; findings by line. */
export function groupByFile(findings: Finding[]): FileGroup[] {
  const map = new Map<string, Finding[]>();
  for (const f of findings) {
    const list = map.get(f.path) ?? [];
    list.push(f);
    map.set(f.path, list);
  }
  const groups: FileGroup[] = [...map.entries()].map(([path, list]) => {
    const sorted = [...list].sort((a, b) => a.line - b.line || score(b) - score(a));
    const worst = SEVERITY_ORDER.find((s) => list.some((f) => f.severity === s)) ?? "nit";
    return { path, findings: sorted, worst };
  });
  return groups.sort(
    (a, b) => SEVERITY_ORDER.indexOf(a.worst) - SEVERITY_ORDER.indexOf(b.worst) || a.path.localeCompare(b.path),
  );
}

export function countBySeverity(findings: Finding[]): Record<Severity, number> {
  const counts: Record<Severity, number> = { blocker: 0, major: 0, minor: 0, nit: 0 };
  for (const f of findings) counts[f.severity] += 1;
  return counts;
}

export function filterFindings(findings: Finding[], severities: Set<Severity>, agent: string | "all"): Finding[] {
  return findings.filter((f) => severities.has(f.severity) && (agent === "all" || f.agent === agent));
}
