import type { FetchLike } from "../src/github.js";

export interface Recorded {
  url: string;
  init?: RequestInit;
}

type Route = (url: string, init?: RequestInit) => Response | undefined;

/** A fetch double that answers from a list of routes and records every call. */
export function fakeFetch(routes: Route[]): { fetch: FetchLike; calls: Recorded[] } {
  const calls: Recorded[] = [];
  const fetch: FetchLike = async (url, init) => {
    calls.push({ url, init });
    for (const r of routes) {
      const res = r(url, init);
      if (res) return res;
    }
    return new Response(JSON.stringify({ message: "Not Found" }), { status: 404 });
  };
  return { fetch, calls };
}

export const jsonRes = (body: unknown, init: ResponseInit = {}) =>
  new Response(JSON.stringify(body), { status: 200, headers: { "content-type": "application/json" }, ...init });

export const PR_JSON = {
  number: 7,
  title: "Add pagination",
  body: "Fixes #3",
  user: { login: "octocat" },
  state: "open",
  draft: false,
  base: { ref: "main", sha: "base000" },
  head: { ref: "feature", sha: "head1234567" },
  html_url: "https://github.com/acme/widgets/pull/7",
  additions: 10,
  deletions: 2,
  changed_files: 2,
};
