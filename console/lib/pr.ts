// Input parsing that mirrors the engine/gateway validation so the user gets feedback before a round trip.

const NAME = /^[\w.-]{1,100}$/;

export interface ParsedPr {
  owner: string;
  repo: string;
  number: number;
  url: string;
}

/** Accepts https://github.com/o/r/pull/12, github.com/o/r/pull/12/files, or o/r#12 (same forms as parse_pr_ref). */
export function parsePrInput(input: string): ParsedPr | null {
  const s = input.trim();
  let m = s.match(/^(?:https?:\/\/)?(?:www\.)?github\.com\/([^/\s]+)\/([^/\s]+)\/pull\/(\d+)(?:[/?#].*)?$/i);
  if (!m) m = s.match(/^([^/\s#]+)\/([^/\s#]+)#(\d+)$/);
  if (!m) return null;
  const [, owner, repo, num] = m;
  const number = Number(num);
  if (!NAME.test(owner) || !NAME.test(repo) || !Number.isSafeInteger(number) || number < 1) return null;
  return { owner, repo, number, url: `https://github.com/${owner}/${repo}/pull/${number}` };
}

/** Accepts owner/name, https://github.com/owner/name(.git), or git@github.com:owner/name.git */
export function parseRepoInput(input: string): { owner: string; name: string } | null {
  const s = input.trim().replace(/\/+$/, "");
  const m =
    s.match(/^(?:https?:\/\/)?(?:www\.)?github\.com\/([^/\s]+)\/([^/\s]+?)(?:\.git)?$/i) ||
    s.match(/^git@github\.com:([^/\s]+)\/([^/\s]+?)(?:\.git)?$/i) ||
    s.match(/^([^/\s]+)\/([^/\s]+)$/);
  if (!m) return null;
  const [, owner, name] = m;
  if (!NAME.test(owner) || !NAME.test(name)) return null;
  return { owner, name };
}
