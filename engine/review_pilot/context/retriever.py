"""Repository context for reviewers.

Queries are derived deterministically from the diff (changed/called symbols), so
retrieval is reproducible and testable. Two backends share one interface:

* ``KeywordRetriever`` - dependency-free BM25 over line-window chunks (default).
* ``LlamaIndexRetriever`` - LlamaIndex ``VectorStoreIndex`` fused with BM25-style
  keyword scores via reciprocal-rank fusion (``pip install review-pilot[index]``).
"""

from __future__ import annotations

import math
import re
from collections import Counter
from typing import Protocol

from review_pilot.diff.parser import FileDiff
from review_pilot.schemas.models import ContextChunk

IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]{2,}")
DEF_NAME = re.compile(r"(?:def|class|function|interface|type|const|let|var)\s+([A-Za-z_]\w*)")
CALL_NAME = re.compile(r"([A-Za-z_]\w*)\s*\(")
STOP = {"self", "this", "return", "import", "from", "def", "class", "function", "const", "let", "var",
        "None", "True", "False", "null", "true", "false", "print", "len", "str", "int", "list", "dict",
        "for", "while", "if", "else", "elif", "try", "except", "await", "async", "new", "public", "private"}


def queries_from_diff(files: list[FileDiff], limit: int = 12) -> list[str]:
    defs: Counter[str] = Counter()
    calls: Counter[str] = Counter()
    for fd in files:
        for text in fd.added_lines.values():
            for m in DEF_NAME.finditer(text):
                defs[m.group(1)] += 1
            for m in CALL_NAME.finditer(text):
                if m.group(1) not in STOP:
                    calls[m.group(1)] += 1
    ordered = [n for n, _ in defs.most_common()] + [n for n, _ in calls.most_common() if n not in defs]
    return [q for q in ordered if q not in STOP][:limit]


def chunk_file(path: str, text: str, window: int = 40, overlap: int = 10) -> list[ContextChunk]:
    lines = text.splitlines()
    chunks, step = [], max(1, window - overlap)
    for start in range(0, max(1, len(lines)), step):
        seg = lines[start:start + window]
        if not seg:
            break
        chunks.append(ContextChunk(id=f"{path}:{start + 1}", path=path, start_line=start + 1,
                                   end_line=start + len(seg), text="\n".join(seg)))
        if start + window >= len(lines):
            break
    return chunks


class Retriever(Protocol):
    def add_documents(self, docs: dict[str, str]) -> None: ...
    def retrieve(self, queries: list[str], top_k: int = 6, char_budget: int = 6000) -> list[ContextChunk]: ...


class KeywordRetriever:
    """Okapi BM25 over identifier tokens."""

    def __init__(self, k1: float = 1.4, b: float = 0.75):
        self.k1, self.b = k1, b
        self.chunks: list[ContextChunk] = []
        self._tf: list[Counter[str]] = []
        self._df: Counter[str] = Counter()

    def add_documents(self, docs: dict[str, str]) -> None:
        for path, text in docs.items():
            for c in chunk_file(path, text):
                toks = Counter(t.lower() for t in IDENT.findall(c.text))
                self.chunks.append(c)
                self._tf.append(toks)
                self._df.update(toks.keys())

    def _score(self, idx: int, q_tokens: list[str]) -> float:
        tf = self._tf[idx]
        n = len(self.chunks)
        avg = sum(sum(t.values()) for t in self._tf) / max(1, n)
        dl = sum(tf.values())
        s = 0.0
        for q in q_tokens:
            if q not in tf:
                continue
            idf = math.log(1 + (n - self._df[q] + 0.5) / (self._df[q] + 0.5))
            s += idf * tf[q] * (self.k1 + 1) / (tf[q] + self.k1 * (1 - self.b + self.b * dl / max(1, avg)))
        return s

    def retrieve(self, queries: list[str], top_k: int = 6, char_budget: int = 6000) -> list[ContextChunk]:
        if not self.chunks or not queries:
            return []
        q_tokens = [q.lower() for q in queries]
        scored = [(self._score(i, q_tokens), i) for i in range(len(self.chunks))]
        scored = [(s, i) for s, i in scored if s > 0]
        scored.sort(key=lambda x: (-x[0], self.chunks[x[1]].id))
        return _pack([self.chunks[i].model_copy(update={"score": round(s, 4)}) for s, i in scored], top_k,
                     char_budget)


def _pack(ranked: list[ContextChunk], top_k: int, char_budget: int) -> list[ContextChunk]:
    out, used = [], 0
    for c in ranked:
        if len(out) >= top_k:
            break
        if used + len(c.text) > char_budget:
            continue
        out.append(c)
        used += len(c.text)
    return out


def rrf(rankings: list[list[str]], k: int = 60) -> dict[str, float]:
    scores: dict[str, float] = {}
    for ranking in rankings:
        for rank, cid in enumerate(ranking):
            scores[cid] = scores.get(cid, 0.0) + 1.0 / (k + rank + 1)
    return scores


class LlamaIndexRetriever:  # pragma: no cover - requires llama-index-core and an embedding model
    """Hybrid retriever: LlamaIndex vector search + BM25, fused with reciprocal-rank fusion."""

    def __init__(self, embed_model=None):
        from llama_index.core import Settings, VectorStoreIndex  # noqa: F401

        if embed_model is not None:
            Settings.embed_model = embed_model
        self._keyword = KeywordRetriever()
        self._nodes = []
        self._index = None

    def add_documents(self, docs: dict[str, str]) -> None:
        from llama_index.core import VectorStoreIndex
        from llama_index.core.schema import TextNode

        self._keyword.add_documents(docs)
        for c in self._keyword.chunks[len(self._nodes):]:
            self._nodes.append(TextNode(id_=c.id, text=c.text,
                                        metadata={"path": c.path, "start": c.start_line, "end": c.end_line}))
        self._index = VectorStoreIndex(self._nodes)

    def retrieve(self, queries: list[str], top_k: int = 6, char_budget: int = 6000) -> list[ContextChunk]:
        if self._index is None or not queries:
            return []
        by_id = {c.id: c for c in self._keyword.chunks}
        vec = self._index.as_retriever(similarity_top_k=top_k * 2)
        vector_rank = [n.node.node_id for n in vec.retrieve(" ".join(queries))]
        kw_rank = [c.id for c in self._keyword.retrieve(queries, top_k=top_k * 2, char_budget=10**9)]
        fused = sorted(rrf([vector_rank, kw_rank]).items(), key=lambda x: -x[1])
        return _pack([by_id[cid].model_copy(update={"score": round(s, 4)}) for cid, s in fused if cid in by_id],
                     top_k, char_budget)


def make_retriever(kind: str = "keyword") -> Retriever:
    if kind == "llamaindex":
        return LlamaIndexRetriever()
    return KeywordRetriever()
