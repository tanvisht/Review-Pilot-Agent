import Link from "next/link";
import { REPO_URL } from "@/lib/config";
import { EngineStatus } from "./EngineStatus";
import { NavLinks } from "./NavLinks";

export function SiteHeader() {
  return (
    <header className="header">
      <div className="header-inner">
        <Link href="/" className="brand" aria-label="Review Pilot home">
          <span className="brand-mark" aria-hidden />
          Review Pilot
        </Link>
        <NavLinks />
        <div className="header-right">
          <EngineStatus />
          <a className="btn btn-sm" href={REPO_URL} target="_blank" rel="noreferrer">
            GitHub ↗
          </a>
        </div>
      </div>
    </header>
  );
}
