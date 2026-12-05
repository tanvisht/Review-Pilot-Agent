"use client";

import { useCallback, useEffect, useState } from "react";
import { ApiError, gateway } from "@/lib/api";
import { parseRepoInput } from "@/lib/pr";
import type { ConnectedRepo } from "@/lib/types";

const CONNECT_ERRORS: Record<string, string> = {
  "already connected": "That repository is already connected.",
  "encryption not configured":
    "The gateway has no GATEWAY_ENCRYPTION_KEY, so it refuses to store tokens. Set one in .env or connect without a token.",
};

export function ConnectRepo() {
  const [repoInput, setRepoInput] = useState("");
  const [token, setToken] = useState("");
  const [live, setLive] = useState(false);
  const [repos, setRepos] = useState<ConnectedRepo[] | null>(null);
  const [listError, setListError] = useState<string | null>(null);
  const [formError, setFormError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [copied, setCopied] = useState(false);

  const parsed = parseRepoInput(repoInput);

  const load = useCallback(() => {
    gateway
      .listRepos()
      .then((r) => {
        setRepos(r);
        setListError(null);
      })
      .catch((e: Error) => {
        setRepos(null);
        setListError(e.message);
      });
  }, []);

  useEffect(load, [load]);

  async function connect(e: React.FormEvent) {
    e.preventDefault();
    setFormError(null);
    setMessage(null);
    if (!parsed) {
      setFormError("Enter a repository as owner/name or a github.com URL.");
      return;
    }
    setBusy(true);
    try {
      const repo = await gateway.connectRepo({ ...parsed, writeEnabled: live, ...(token.trim() ? { token: token.trim() } : {}) });
      setMessage(`Connected ${repo.owner}/${repo.name} (${repo.writeEnabled ? "live" : "dry-run"}).`);
      setRepoInput("");
      setToken("");
      load();
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : String(err);
      setFormError(CONNECT_ERRORS[msg] ?? msg);
    } finally {
      setBusy(false);
    }
  }

  async function disconnect(r: ConnectedRepo) {
    if (!window.confirm(`Disconnect ${r.owner}/${r.name}? Webhooks from it will be ignored.`)) return;
    try {
      await gateway.disconnectRepo(r.id);
      load();
    } catch (err) {
      setListError(err instanceof Error ? err.message : String(err));
    }
  }

  async function copyWebhook() {
    try {
      await navigator.clipboard.writeText(gateway.webhookUrl);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {
      /* clipboard unavailable (insecure context): the URL is visible to copy by hand */
    }
  }

  return (
    <>
      <section className="section xc" style={{ borderTop: 0 }}>
        <div className="pad" style={{ paddingBottom: "var(--pad)" }}>
          <div className="eyebrow">Connect</div>
          <h1 className="h2" style={{ marginTop: 18 }}>
            Connect a repository.
          </h1>
          <p className="lede" style={{ marginBottom: 0 }}>
            Register a repo with the gateway, then point a GitHub webhook at it. Every opened or updated pull request is queued for review.
          </p>
        </div>
      </section>

      <section className="section xc">
        <div className="cols cols-2">
          <form className="pad-sm" onSubmit={connect} style={{ display: "grid", gap: 20, alignContent: "start" }} aria-label="Connect a repository">
            <div className="eyebrow">01 · Register</div>
            <div className="field">
              <label className="label" htmlFor="repo">
                Repository
              </label>
              <input
                id="repo"
                className="input mono"
                placeholder="owner/name"
                value={repoInput}
                onChange={(e) => setRepoInput(e.target.value)}
                autoComplete="off"
                spellCheck={false}
              />
              <span className="hint">{repoInput && !parsed ? "Expected owner/name." : parsed ? `→ ${parsed.owner}/${parsed.name}` : "owner/name or https://github.com/owner/name"}</span>
            </div>
            <div className="field">
              <label className="label" htmlFor="token">
                Fine-grained token <span className="dim">(optional)</span>
              </label>
              <input id="token" className="input mono" type="password" placeholder="github_pat_…" value={token} onChange={(e) => setToken(e.target.value)} autoComplete="off" />
              <span className="hint">Scopes: contents:read, pull_requests:write. Stored AES-GCM encrypted by the gateway and never returned.</span>
            </div>
            <fieldset style={{ border: 0, padding: 0, margin: 0, display: "grid", gap: 10 }}>
              <legend className="label" style={{ marginBottom: 8 }}>
                Mode
              </legend>
              <label className="check">
                <input type="radio" name="mode" checked={!live} onChange={() => setLive(false)} />
                <span>
                  Dry-run <span className="dim small">— review and render in the console; post nothing.</span>
                </span>
              </label>
              <label className="check">
                <input type="radio" name="mode" checked={live} onChange={() => setLive(true)} />
                <span>
                  Live <span className="dim small">— post one review per PR. Also needs REVIEW_PILOT_ALLOW_WRITE=1 on the engine.</span>
                </span>
              </label>
            </fieldset>
            {formError ? (
              <p className="error" role="alert" style={{ margin: 0 }}>
                {formError}
              </p>
            ) : null}
            {message ? (
              <p className="okmsg" role="status" style={{ margin: 0 }}>
                {message}
              </p>
            ) : null}
            <div className="row">
              <button className="btn btn-primary" type="submit" disabled={busy}>
                {busy ? "Connecting…" : "Connect →"}
              </button>
              <button type="button" className="btn" disabled title="GitHub App installation flow is on the roadmap">
                Install GitHub App (soon)
              </button>
            </div>
          </form>

          <div className="pad-sm" style={{ display: "grid", gap: 20, alignContent: "start" }}>
            <div className="eyebrow">02 · Add the webhook</div>
            <p className="muted" style={{ margin: 0 }}>
              In the repository: Settings → Webhooks → Add webhook.
            </p>
            <div className="panel">
              <div className="panel-head">
                webhook
                <button type="button" className="btn btn-sm" style={{ marginLeft: "auto" }} onClick={copyWebhook}>
                  {copied ? "copied" : "copy URL"}
                </button>
              </div>
              <pre className="code">
                <span className="c">Payload URL   </span>
                {gateway.webhookUrl}
                {"\n"}
                <span className="c">Content type  </span>application/json
                {"\n"}
                <span className="c">Secret        </span>$GITHUB_WEBHOOK_SECRET
                {"\n"}
                <span className="c">Events        </span>Pull requests
              </pre>
            </div>
            <p className="hint" style={{ margin: 0 }}>
              GitHub must be able to reach the gateway. For local testing, forward deliveries to port 8080 with a tunnel such as smee.io.
            </p>

            <div className="eyebrow" style={{ marginTop: 12 }}>
              03 · Connected
            </div>
            {listError ? (
              <div className="empty">
                <div className="error">Gateway unreachable: {listError}</div>
                <div style={{ marginTop: 8 }}>
                  Start it with <span className="mono">docker compose -f deploy/docker-compose.yml up gateway redis</span>
                </div>
              </div>
            ) : repos === null ? (
              <p className="hint">loading…</p>
            ) : repos.length === 0 ? (
              <div className="empty">No repositories connected yet.</div>
            ) : (
              <ul className="list" aria-label="Connected repositories">
                {repos.map((r) => (
                  <li key={r.id}>
                    <span className="mono">
                      {r.owner}/{r.name}
                    </span>
                    <span className="pill">{r.writeEnabled ? "live" : "dry-run"}</span>
                    {r.hasToken ? <span className="pill">token</span> : null}
                    <button type="button" className="btn btn-sm" style={{ marginLeft: "auto" }} onClick={() => disconnect(r)}>
                      Disconnect
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </div>
      </section>
    </>
  );
}
