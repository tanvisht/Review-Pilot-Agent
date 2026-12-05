"use client";

import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useCallback, useEffect, useMemo, useState } from "react";
import { ApiError, engine } from "@/lib/api";
import { indexDiff } from "@/lib/diff";
import { isTerminal } from "@/lib/pipeline";
import { parsePrInput } from "@/lib/pr";
import { SAMPLE_DIFF } from "@/lib/sample";
import type { EngineHealth, JobSummary } from "@/lib/types";
import { useReviewStream } from "@/lib/useReviewStream";
import { FindingsView } from "./FindingsView";
import { PipelineView } from "./PipelineView";

type Mode = "pr" | "diff";
const DIFF_KEY = (id: string) => `review-pilot:diff:${id}`;

function ago(ts: number): string {
  const s = Math.max(0, Math.round(Date.now() / 1000 - ts));
  if (s < 60) return `${s}s ago`;
  if (s < 3600) return `${Math.round(s / 60)}m ago`;
  return `${Math.round(s / 3600)}h ago`;
}

export function ReviewConsole() {
  const router = useRouter();
  const pathname = usePathname();
  const params = useSearchParams();
  const jobId = params.get("job");

  const [mode, setMode] = useState<Mode>("pr");
  const [prUrl, setPrUrl] = useState("");
  const [token, setToken] = useState("");
  const [post, setPost] = useState(false);
  const [diff, setDiff] = useState("");
  const [title, setTitle] = useState("Pasted diff");
  const [submitting, setSubmitting] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const [health, setHealth] = useState<EngineHealth | null>(null);
  const [recent, setRecent] = useState<JobSummary[]>([]);
  const [jobDiff, setJobDiff] = useState<string | null>(null);

  const state = useReviewStream(jobId);
  const parsed = parsePrInput(prUrl);

  const loadRecent = useCallback(() => {
    engine
      .listReviews()
      .then((list) => setRecent(list.slice(0, 8)))
      .catch(() => setRecent([]));
  }, []);

  useEffect(() => {
    engine.health().then(setHealth).catch(() => setHealth(null));
    loadRecent();
  }, [loadRecent]);

  useEffect(() => {
    if (isTerminal(state.status)) loadRecent();
  }, [state.status, loadRecent]);

  useEffect(() => {
    setJobDiff(jobId ? sessionStorage.getItem(DIFF_KEY(jobId)) : null);
  }, [jobId]);

  const diffIndex = useMemo(() => (jobDiff ? indexDiff(jobDiff) : null), [jobDiff]);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setFormError(null);
    if (mode === "pr" && !parsed) {
      setFormError("Enter a pull request URL like https://github.com/owner/repo/pull/42 or owner/repo#42.");
      return;
    }
    if (mode === "diff" && !diff.trim()) {
      setFormError("Paste a unified diff (git diff output).");
      return;
    }
    setSubmitting(true);
    try {
      const started =
        mode === "pr"
          ? await engine.reviewPr({ pr_url: parsed!.url, post, ...(token.trim() ? { github_token: token.trim() } : {}) })
          : await engine.reviewDiff({ diff, title: title.trim() || "Pasted diff" });
      if (mode === "diff") {
        try {
          sessionStorage.setItem(DIFF_KEY(started.job_id), diff);
        } catch {
          /* storage full or disabled: findings still render without inline diff */
        }
      }
      setToken("");
      router.replace(`${pathname}?job=${started.job_id}`, { scroll: false });
    } catch (err) {
      setFormError(err instanceof ApiError ? err.message : String(err));
    } finally {
      setSubmitting(false);
    }
  }

  const running = jobId !== null && !isTerminal(state.status);

  return (
    <>
      <section className="section xc" style={{ borderTop: 0 }}>
        <div className="pad" style={{ paddingBottom: "var(--pad)" }}>
          <div className="eyebrow">Review a PR</div>
          <h1 className="h2" style={{ marginTop: 18 }}>
            Watch the graph run.
          </h1>
        </div>
      </section>

      <section className="section xc">
        <div className="cols cols-split">
          {/* ---------- form ---------- */}
          <form className="pad-sm" onSubmit={submit} style={{ display: "grid", gap: 20, alignContent: "start" }} aria-label="Start a review">
            <div className="tabs" role="tablist" aria-label="Input">
              <button type="button" role="tab" className="tab" aria-selected={mode === "pr"} onClick={() => setMode("pr")}>
                PR URL
              </button>
              <button type="button" role="tab" className="tab" aria-selected={mode === "diff"} onClick={() => setMode("diff")}>
                Paste diff
              </button>
            </div>

            {mode === "pr" ? (
              <>
                <div className="field">
                  <label className="label" htmlFor="pr-url">
                    Pull request
                  </label>
                  <input
                    id="pr-url"
                    className="input mono"
                    placeholder="https://github.com/owner/repo/pull/42"
                    value={prUrl}
                    onChange={(e) => setPrUrl(e.target.value)}
                    autoComplete="off"
                    spellCheck={false}
                  />
                  <span className="hint">{prUrl && !parsed ? "Not a GitHub pull request reference yet." : parsed ? `→ ${parsed.owner}/${parsed.repo}#${parsed.number}` : "Public repos work without a token."}</span>
                </div>
                <div className="field">
                  <label className="label" htmlFor="pr-token">
                    GitHub token <span className="dim">(optional)</span>
                  </label>
                  <input
                    id="pr-token"
                    className="input mono"
                    type="password"
                    placeholder="github_pat_…"
                    value={token}
                    onChange={(e) => setToken(e.target.value)}
                    autoComplete="off"
                  />
                  <span className="hint">Sent with this request only; the engine does not store it. Leave empty to use the server&apos;s GITHUB_TOKEN.</span>
                </div>
                <label className="check">
                  <input type="checkbox" checked={post} disabled={!health?.write_enabled} onChange={(e) => setPost(e.target.checked)} />
                  <span>
                    Post the review to GitHub
                    <br />
                    <span className="dim small">
                      {health?.write_enabled ? "Live mode: one review with inline comments." : "Disabled on this server (REVIEW_PILOT_ALLOW_WRITE=0). Dry-run renders here only."}
                    </span>
                  </span>
                </label>
              </>
            ) : (
              <>
                <div className="field">
                  <label className="label" htmlFor="diff-title">
                    Title
                  </label>
                  <input id="diff-title" className="input" value={title} onChange={(e) => setTitle(e.target.value)} />
                </div>
                <div className="field">
                  <div className="row" style={{ justifyContent: "space-between" }}>
                    <label className="label" htmlFor="diff-text">
                      Unified diff
                    </label>
                    <button type="button" className="btn btn-sm" onClick={() => { setDiff(SAMPLE_DIFF); setTitle("Sample: orders endpoint"); }}>
                      Load sample
                    </button>
                  </div>
                  <textarea
                    id="diff-text"
                    className="textarea"
                    placeholder="git diff main...feature"
                    value={diff}
                    onChange={(e) => setDiff(e.target.value)}
                    spellCheck={false}
                  />
                  <span className="hint">No GitHub access needed. Findings show inline against this diff.</span>
                </div>
              </>
            )}

            {formError ? (
              <p className="error" role="alert" style={{ margin: 0 }}>
                {formError}
              </p>
            ) : null}

            <div className="row">
              <button className="btn btn-primary" type="submit" disabled={submitting || running}>
                {submitting ? "Starting…" : running ? "Reviewing…" : "Start review →"}
              </button>
              {jobId ? (
                <button type="button" className="btn" onClick={() => router.replace(pathname, { scroll: false })}>
                  New review
                </button>
              ) : null}
            </div>

            <div>
              <div className="label" style={{ marginBottom: 6 }}>
                Recent reviews
              </div>
              {recent.length === 0 ? (
                <p className="hint" style={{ margin: 0 }}>
                  None yet on this engine.
                </p>
              ) : (
                <ul className="list">
                  {recent.map((j) => (
                    <li key={j.id}>
                      <span className={`dot ${j.status === "done" ? "dot-ok" : j.status === "failed" ? "dot-bad" : "dot-run"}`} />
                      <a href={`${pathname}?job=${j.id}`} className="mono small" style={{ overflowWrap: "anywhere" }} onClick={(e) => { e.preventDefault(); router.replace(`${pathname}?job=${j.id}`, { scroll: false }); }}>
                        {j.target}
                      </a>
                      <span className="num" style={{ marginLeft: "auto" }}>
                        {ago(j.created_at)}
                      </span>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </form>

          {/* ---------- live run ---------- */}
          <div className="pad-sm" aria-live="polite">
            {!jobId ? (
              <div className="empty" style={{ minHeight: 320, display: "grid", placeContent: "center", gap: 10 }}>
                <span className="mono">no review running</span>
                <span>Start one on the left. Each graph node lights up here as the engine reports it.</span>
              </div>
            ) : (
              <div style={{ display: "grid", gap: 28 }}>
                <div className="row" style={{ justifyContent: "space-between" }}>
                  <span className="mono small">
                    job <span className="dim">{jobId}</span>
                  </span>
                  <span className="pill">
                    <span className={`dot ${state.status === "done" ? "dot-ok" : state.status === "failed" ? "dot-bad" : "dot-run"}`} />
                    {state.status}
                  </span>
                </div>
                {state.error ? (
                  <p className="error" role="alert" style={{ margin: 0 }}>
                    {state.error}
                  </p>
                ) : null}
                {state.warnings.length ? (
                  <ul className="list small muted">
                    {state.warnings.map((w, i) => (
                      <li key={i}>⚠ {w}</li>
                    ))}
                  </ul>
                ) : null}
                <PipelineView state={state} />
                {state.result ? (
                  <div>
                    <div className="eyebrow" style={{ marginBottom: 12 }}>
                      Findings · {state.result.pr.ref.owner}/{state.result.pr.ref.repo}#{state.result.pr.ref.number}
                      {state.result.pr.title ? ` · ${state.result.pr.title}` : ""}
                    </div>
                    <FindingsView result={state.result} diff={diffIndex} />
                  </div>
                ) : null}
              </div>
            )}
          </div>
        </div>
      </section>
    </>
  );
}
