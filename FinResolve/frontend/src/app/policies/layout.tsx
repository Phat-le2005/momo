import type { Metadata } from "next";
import Link from "next/link";
import { FinResolveBrand } from "@/components/WorkspaceNavigation";
import { PortalSignOut } from "@/components/auth/PortalSignOut";
import type { ReactNode } from "react";

export const metadata: Metadata = {
  title: "Chính sách & tri thức | FinResolve AI",
  description: "Tra cứu nguồn, phiên bản và phạm vi chính sách thanh toán và thương mại.",
};

export default function PoliciesLayout({ children }: { children: ReactNode }) {
  return (
    <div className="fr-workspace">
      <a className="fr-skip" href="#main">Đến nội dung chính</a>
      <header className="fr-site-header">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-4 px-4 py-4 sm:px-6">
          <FinResolveBrand />
          <nav aria-label="Điều hướng kho tri thức" className="flex flex-wrap gap-x-5 gap-y-2 text-sm font-semibold text-slate-700">
            <Link prefetch={false} href="/policies">Kho chính sách</Link>
            <Link prefetch={false} href="/policies/sources">Danh mục nguồn</Link>
            <Link prefetch={false} href="/policies/playground">Mô phỏng</Link>
            <Link prefetch={false} href="/experience">Không gian vận hành</Link>
          </nav>
          <PortalSignOut />
        </div>
      </header>
      <main id="main" className="mx-auto w-full max-w-6xl min-w-0 space-y-6 px-4 py-8 sm:px-6 sm:py-10">{children}</main>
      <footer className="mx-auto max-w-6xl border-t border-blue-100 px-4 py-6 text-sm text-slate-600 sm:px-6">
        Kho nghiên cứu độc lập của FinResolve. Không phải trang chính thức của MoMo hay các đơn vị phát hành.
      </footer>
    </div>
  );
}
