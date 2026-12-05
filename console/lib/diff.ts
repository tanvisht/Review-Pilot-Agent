// Minimal unified-diff reader for showing a finding's lines inline.
// Only needs the RIGHT side (new file), which is what findings are anchored to.

export interface DiffLine {
  kind: "add" | "context" | "del";
  newLine: number | null;
  oldLine: number | null;
  text: string;
}

export type DiffIndex = Map<string, DiffLine[]>;

const HUNK = /^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@/;

function stripPrefix(p: string): string {
  return p.replace(/^[ab]\//, "").replace(/\t.*$/, "");
}

export function indexDiff(diff: string): DiffIndex {
  const files: DiffIndex = new Map();
  let current: DiffLine[] | null = null;
  let oldNo = 0;
  let newNo = 0;
  let inHunk = false;

  for (const raw of diff.replace(/\r\n/g, "\n").split("\n")) {
    if (raw.startsWith("diff --git ")) {
      current = null;
      inHunk = false;
      continue;
    }
    if (!inHunk && raw.startsWith("+++ ")) {
      const path = raw.slice(4).trim();
      if (path === "/dev/null") {
        current = null;
      } else {
        current = [];
        files.set(stripPrefix(path), current);
      }
      continue;
    }
    if (raw.startsWith("--- ") && !inHunk) continue;
    const h = raw.match(HUNK);
    if (h) {
      oldNo = Number(h[1]);
      newNo = Number(h[2]);
      inHunk = current !== null;
      continue;
    }
    if (!inHunk || !current) continue;
    if (raw.startsWith("+")) {
      current.push({ kind: "add", newLine: newNo++, oldLine: null, text: raw.slice(1) });
    } else if (raw.startsWith("-")) {
      current.push({ kind: "del", newLine: null, oldLine: oldNo++, text: raw.slice(1) });
    } else if (raw.startsWith(" ") || raw === "") {
      current.push({ kind: "context", newLine: newNo++, oldLine: oldNo++, text: raw.slice(1) });
    } else if (raw.startsWith("\\")) {
      continue; // "\ No newline at end of file"
    } else {
      inHunk = false;
    }
  }
  return files;
}

/** Lines of the diff around [line, endLine] on the new side, with `pad` lines of surrounding diff. */
export function excerpt(index: DiffIndex, path: string, line: number, endLine?: number | null, pad = 3): DiffLine[] {
  const lines = index.get(path);
  if (!lines) return [];
  const end = endLine ?? line;
  const first = lines.findIndex((l) => l.newLine !== null && l.newLine >= line);
  if (first < 0 || (lines[first].newLine ?? 0) > end) return [];
  let last = first;
  for (let i = first; i < lines.length; i++) {
    const n = lines[i].newLine;
    if (n !== null && n > end) break;
    last = i;
  }
  return lines.slice(Math.max(0, first - pad), last + pad + 1);
}
