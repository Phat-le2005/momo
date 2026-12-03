import type { Metadata } from "next";
import { Suspense } from "react";
import { DemoWorkbench } from "@/components/DemoWorkbench";

export const metadata: Metadata = { title: "AI Mission Control & Agent Console — FinResolve AI" };

export default function DemoPage() {
  return (
    <Suspense fallback={<div className="p-6 text-sm text-slate-500">Đang tải không gian kỹ thuật…</div>}>
      <DemoWorkbench />
    </Suspense>
  );
}
