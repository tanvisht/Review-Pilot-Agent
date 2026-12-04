"""Unified-diff parser with a RIGHT-side line map.

The parser is count-driven: inside a hunk it consumes exactly ``old_len`` /
``new_len`` lines, so content lines that *look* like headers (e.g. a removed
line ``-- foo`` rendering as ``--- foo``) are never misread.

GitHub "position" (the legacy review-comment anchor) is the 1-based offset of a
line below the file's first ``@@`` header, where later ``@@`` headers also
count as a line. We record it so both the legacy and the ``line``/``side`` APIs
can be served.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal

HUNK_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@ ?(.*)$")
GIT_HEADER_RE = re.compile(r'^diff --git "?a/(.+?)"? "?b/(.+?)"?$')

LineKind = Literal["+", "-", " "]
FileStatus = Literal["added", "modified", "deleted", "renamed"]


@dataclass(frozen=True)
class DiffLine:
    kind: LineKind
    content: str
    old_lineno: int | None
    new_lineno: int | None
    position: int


@dataclass
class Hunk:
    old_start: int
    old_len: int
    new_start: int
    new_len: int
    header: str
    lines: list[DiffLine] = field(default_factory=list)

    @property
    def right_lines(self) -> set[int]:
        return {ln.new_lineno for ln in self.lines if ln.new_lineno is not None}


@dataclass
class FileDiff:
    path: str
    old_path: str | None
    status: FileStatus = "modified"
    is_binary: bool = False
    hunks: list[Hunk] = field(default_factory=list)

    @property
    def added_lines(self) -> dict[int, str]:
        return {ln.new_lineno: ln.content for h in self.hunks for ln in h.lines
                if ln.kind == "+" and ln.new_lineno is not None}

    @property
    def right_lines(self) -> set[int]:
        out: set[int] = set()
        for h in self.hunks:
            out |= h.right_lines
        return out

    @property
    def additions(self) -> int:
        return sum(1 for h in self.hunks for ln in h.lines if ln.kind == "+")

    @property
    def deletions(self) -> int:
        return sum(1 for h in self.hunks for ln in h.lines if ln.kind == "-")

    def hunk_for(self, line: int) -> Hunk | None:
        for h in self.hunks:
            if line in h.right_lines:
                return h
        return None

    def position_of(self, line: int) -> int | None:
        for h in self.hunks:
            for ln in h.lines:
                if ln.new_lineno == line:
                    return ln.position
        return None

    def render(self, max_lines: int | None = None) -> str:
        """Render hunks with explicit new-file line numbers, the format agents see."""
        out = [f"### {self.path} ({self.status})"]
        count = 0
        for h in self.hunks:
            out.append(f"@@ -{h.old_start},{h.old_len} +{h.new_start},{h.new_len} @@ {h.header}".rstrip())
            for ln in h.lines:
                num = f"{ln.new_lineno:>5}" if ln.new_lineno is not None else "     "
                out.append(f"{num} {ln.kind}{ln.content}")
                count += 1
                if max_lines is not None and count >= max_lines:
                    out.append("      ... (truncated)")
                    return "\n".join(out)
        return "\n".join(out)


class DiffParseError(ValueError):
    pass


def _strip_prefix(p: str) -> str | None:
    p = p.strip().split("\t", 1)[0]
    if p == "/dev/null":
        return None
    if p.startswith(("a/", "b/")):
        return p[2:]
    return p


def parse_unified_diff(text: str) -> list[FileDiff]:
    files: list[FileDiff] = []
    cur: FileDiff | None = None
    hunk: Hunk | None = None
    old_left = new_left = 0
    old_no = new_no = 0
    position = 0
    pending_old: str | None = None

    lines = text.splitlines()
    i = 0
    while i < len(lines):
        raw = lines[i]
        i += 1

        # Inside a hunk body: consume by counts.
        if hunk is not None and (old_left > 0 or new_left > 0):
            if raw.startswith("\\"):  # "\ No newline at end of file"
                continue
            kind = raw[:1] if raw else " "
            content = raw[1:] if raw else ""
            if kind not in "+- ":
                raise DiffParseError(f"unexpected line in hunk: {raw!r}")
            position += 1
            if kind == "+":
                hunk.lines.append(DiffLine("+", content, None, new_no, position))
                new_no += 1
                new_left -= 1
            elif kind == "-":
                hunk.lines.append(DiffLine("-", content, old_no, None, position))
                old_no += 1
                old_left -= 1
            else:
                hunk.lines.append(DiffLine(" ", content, old_no, new_no, position))
                old_no += 1
                new_no += 1
                old_left -= 1
                new_left -= 1
            continue
        if raw.startswith("\\"):
            continue

        m = GIT_HEADER_RE.match(raw)
        if m:
            cur = FileDiff(path=m.group(2), old_path=m.group(1))
            files.append(cur)
            hunk, position, pending_old = None, 0, None
            continue

        if raw.startswith("--- "):
            pending_old = raw[4:]
            continue
        if raw.startswith("+++ "):
            new_path = _strip_prefix(raw[4:])
            old_path = _strip_prefix(pending_old) if pending_old is not None else None
            if cur is None or cur.hunks:
                # Plain diff without "diff --git" headers: each ---/+++ pair starts a file.
                cur = FileDiff(path=new_path or old_path or "", old_path=old_path)
                files.append(cur)
                position = 0
            if new_path is None:
                cur.status = "deleted"
                cur.path = old_path or cur.path
            elif old_path is None:
                cur.status = "added"
                cur.path = new_path
            else:
                cur.path = new_path
                cur.old_path = old_path
                if old_path != new_path and cur.status == "modified":
                    cur.status = "renamed"
            hunk, pending_old = None, None
            continue

        hm = HUNK_RE.match(raw)
        if hm:
            if cur is None:
                raise DiffParseError("hunk header before any file header")
            o_start, o_len, n_start, n_len, header = hm.groups()
            hunk = Hunk(int(o_start), int(o_len) if o_len is not None else 1,
                        int(n_start), int(n_len) if n_len is not None else 1, header.strip())
            cur.hunks.append(hunk)
            if len(cur.hunks) > 1:
                position += 1  # later hunk headers occupy a position
            old_no, new_no = hunk.old_start, hunk.new_start
            old_left, new_left = hunk.old_len, hunk.new_len
            continue

        if cur is not None:
            if raw.startswith("new file mode"):
                cur.status = "added"
            elif raw.startswith("deleted file mode"):
                cur.status = "deleted"
            elif raw.startswith("rename from "):
                cur.old_path = raw[len("rename from "):]
                cur.status = "renamed"
            elif raw.startswith("rename to "):
                cur.path = raw[len("rename to "):]
                cur.status = "renamed"
            elif raw.startswith("Binary files") or raw.startswith("GIT binary patch"):
                cur.is_binary = True

    if hunk is not None and (old_left > 0 or new_left > 0):
        raise DiffParseError(f"truncated hunk in {cur.path if cur else '?'}")
    return files
