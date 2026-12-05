import type { Metadata } from "next";
import { ConnectRepo } from "@/components/ConnectRepo";

export const metadata: Metadata = { title: "Connect a repository" };

export default function ConnectPage() {
  return <ConnectRepo />;
}
