"use client";

import Link from "next/link";
import { Suspense } from "react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { ApiHealthIndicator } from "./ApiHealth";
import { MockBadge } from "./MockBadge";
import { FinResolveBrand, TechnicalLinks } from "./WorkspaceNavigation";
import { PortalSignOut } from "./auth/PortalSignOut";
import { ReturnToWorkspace, WorkspaceReturnLink } from "./WorkspaceReturnLink";
import { demoTabHref } from "@/lib/workspace-navigation";

function DemoHeaderSwitcher() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const isAgentConsole = searchParams.get("tab") === "agent-console";

  function switchTab(next: "mission-control" | "agent-console") {
    if (isAgentConsole === (next === "agent-console")) return;
    router.push(demoTabHref(searchParams.toString(), next), { scroll: false });
  }

  return (
    <div
      role="tablist"
      aria-label="Chuyển đổi giữa Mission Control và Agent Console"
      className="inline-flex items-center rounded-lg border border-slate-200 bg-slate-100 p-0.5"
    >
      <button
        type="button"
        role="tab"
        aria-selected={!isAgentConsole}
        onClick={() => switchTab("mission-control")}
        className={`rounded-md px-3 py-1.5 text-xs font-semibold transition-colors ${
          !isAgentConsole
            ? "bg-[#A50064] text-white shadow-xs"
            : "text-slate-600 hover:text-slate-900"
        }`}
      >
        Mission Control
      </button>
      <button
        type="button"
        role="tab"
        aria-selected={isAgentConsole}
        onClick={() => switchTab("agent-console")}
        className={`rounded-md px-3 py-1.5 text-xs font-semibold transition-colors ${
          isAgentConsole
            ? "bg-[#A50064] text-white shadow-xs"
            : "text-slate-600 hover:text-slate-900"
        }`}
      >
        Agent Console
      </button>
    </div>
  );
}

export function SiteHeader({ technicalTrace = false }: { technicalTrace?: boolean }) {
  const pathname = usePathname();
  const onDemo = pathname === "/demo";

  return (
    <header className={"fr-site-header sticky top-0 z-40" + (technicalTrace ? " fr-trace-header" : "")}>
      <div className="fr-site-header-inner">
        <FinResolveBrand />
        <nav aria-label="Điều hướng FinResolve" className="ml-auto flex flex-wrap items-center gap-2">
          {onDemo || pathname === "/agent-console" ? (
            <Suspense fallback={<ReturnToWorkspace />}><WorkspaceReturnLink /></Suspense>
          ) : (
            <Link href="/experience" className="fr-button">
              {technicalTrace ? "Vận hành" : "Không gian vận hành"}
            </Link>
          )}
          {!technicalTrace && (
            <Link href="/policies" className="fr-button">
              Kho chính sách
            </Link>
          )}
          {onDemo ? (
            <Suspense fallback={null}>
              <DemoHeaderSwitcher />
            </Suspense>
          ) : (
            <details className="fr-context-menu relative">
              <summary className="fr-button">{technicalTrace ? "Công cụ" : "Công cụ kỹ thuật"}</summary>
              <div>
                {technicalTrace && (
                  <Link href="/policies" className="fr-button w-full">
                    Kho chính sách
                  </Link>
                )}
                <TechnicalLinks pathname={pathname} />
              </div>
            </details>
          )}
        </nav>
        <PortalSignOut />
        {!technicalTrace && (
          <div className="flex flex-wrap items-center gap-2">
            {!onDemo && <MockBadge compact />}
            <ApiHealthIndicator />
          </div>
        )}
      </div>
    </header>
  );
}
