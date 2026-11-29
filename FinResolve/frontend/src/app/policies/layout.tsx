import type { Metadata } from "next";
import Link from "next/link";
import type { ReactNode } from "react";

export const metadata: Metadata = {
  title: "Chính sách & tri thức | FinResolve AI",
  description: "Tra cứu nguồn, phiên bản và phạm vi chính sách thanh toán và thương mại.",
};

export default function PoliciesLayout({ children }: { children: ReactNode }) {
  return (
    <div className="min-h-screen bg-[#f4f8ff] text-[#0b1739]">
      <header className="border-b border-blue-100 bg-white">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-4 px-4 py-4 sm:px-6">
          <Link href="/" className="text-lg font-bold text-blue-800">FinResolve AI</Link>
          <nav aria-label="Điều hướng kho tri thức" className="flex flex-wrap gap-x-5 gap-y-2 text-sm font-semibold text-slate-700">
            <Link prefetch={false} href="/policies">Kho chính sách</Link>
            <Link prefetch={false} href="/policies/sources">Danh mục nguồn</Link>
            <Link prefetch={false} href="/policies/playground">Mô phỏng</Link>
          </nav>
        </div>
      </header>
      <div className="mx-auto max-w-6xl space-y-6 px-4 py-8 sm:px-6 sm:py-12">{children}</div>
      <footer className="mx-auto max-w-6xl border-t border-blue-100 px-4 py-6 text-sm text-slate-600 sm:px-6">
        Kho nghiên cứu độc lập của FinResolve. Không phải trang chính thức của MoMo hay các đơn vị phát hành.
      </footer>
    </div>
  );
}
