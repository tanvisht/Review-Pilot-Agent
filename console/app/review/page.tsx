import type { Metadata } from "next";
import { Suspense } from "react";
import { ReviewConsole } from "@/components/ReviewConsole";

export const metadata: Metadata = { title: "Review a PR" };

export default function ReviewPage() {
  return (
    <Suspense fallback={<div className="pad mono dim">loading…</div>}>
      <ReviewConsole />
    </Suspense>
  );
}
