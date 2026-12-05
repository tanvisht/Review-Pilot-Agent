import Link from "next/link";
import { REPO_URL } from "@/lib/config";

export function SiteFooter() {
  return (
    <footer className="footer">
      <div className="frame" style={{ minHeight: 0 }}>
        <div className="pad-sm">
          <span className="mono">Review Pilot</span>
          <span>MIT licensed</span>
          <Link href="/connect">Connect</Link>
          <Link href="/review">Review a PR</Link>
          <a href={`${REPO_URL}#readme`} target="_blank" rel="noreferrer">
            Design doc ↗
          </a>
          <span style={{ marginLeft: "auto" }} className="mono">
            dry-run by default · write tools are opt-in
          </span>
        </div>
      </div>
    </footer>
  );
}
