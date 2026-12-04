"use client";

import { usePathname } from "next/navigation";
import type { ReactNode } from "react";
import { IS_PRODUCTION_UI } from "@/lib/runtime-mode";
import { SiteHeader } from "./SiteHeader";

export function AppShell({ children }: { children: ReactNode }) {
  const path = usePathname();
  if (path === "/login") {
    return <main id="main">{children}</main>;
  }
  if (path === "/") {
    return <><a className="fr-skip" href="#main">Đến nội dung chính</a>
      <main id="main" tabIndex={-1} className="min-h-screen min-w-0">{children}</main></>;
  }
  if (path.startsWith("/experience") || path.startsWith("/policies")) {
    return <div className="min-h-screen min-w-0">{children}</div>;
  }
  if (path === "/agent-console") {
    return <div className="min-h-screen min-w-0"><SiteHeader />{children}</div>;
  }
  if (path === "/demo") {
    return (
      <div className="flex min-h-screen min-w-0 flex-col bg-[#F5F7FB]">
        <a className="fr-skip" href="#main">Đến nội dung chính</a>
        <SiteHeader />
        <main id="main" tabIndex={-1} className="min-w-0 flex-1 w-full">
          {children}
        </main>
      </div>
    );
  }
  const ownsMain = path === "/admin/gemini-gateway" || path === "/shared-sandbox";
  return <>
    <a className="fr-skip" href={ownsMain ? "#technical-content" : "#main"}>Đến nội dung chính</a>
    <SiteHeader />
    {ownsMain ? (
      <div id="technical-content" tabIndex={-1} className="mx-auto w-full max-w-7xl min-w-0 px-4 py-6">{children}</div>
    ) : (
      <main id="main" tabIndex={-1} className="mx-auto w-full max-w-7xl min-w-0 px-4 py-6 sm:px-6">{children}</main>
    )}
    {!IS_PRODUCTION_UI && (
      <footer className="mx-auto w-full max-w-7xl px-4 pb-8 text-xs text-slate-600 sm:px-6">
        Dữ liệu mô phỏng (MOCK). Vui lòng không nhập thông tin tài khoản ngân hàng hay mật khẩu.
      </footer>
    )}
  </>;
}
