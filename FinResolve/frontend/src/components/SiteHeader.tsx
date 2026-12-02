"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { ApiHealthIndicator } from "./ApiHealth";
import { MockBadge } from "./MockBadge";
import { FinResolveBrand, TechnicalLinks } from "./WorkspaceNavigation";

export function SiteHeader({ technicalTrace = false }: { technicalTrace?: boolean }) {
  const pathname = usePathname();
  return <header className={"fr-site-header" + (technicalTrace ? " fr-trace-header" : "")}>
    <div className="fr-site-header-inner">
      <FinResolveBrand />
      <nav aria-label="Điều hướng FinResolve" className="ml-auto">
        <Link href="/experience" className="fr-button">{technicalTrace ? "Vận hành" : "Không gian vận hành"}</Link>
        {!technicalTrace && <Link href="/policies" className="fr-button">Kho chính sách</Link>}
        <details className="fr-context-menu relative">
          <summary className="fr-button">{technicalTrace ? "Công cụ" : "Công cụ kỹ thuật"}</summary>
          <div>
            {technicalTrace && <Link href="/policies" className="fr-button w-full">Kho chính sách</Link>}
            <TechnicalLinks pathname={pathname} />
          </div>
        </details>
      </nav>
      {!technicalTrace && <div className="flex flex-wrap items-center gap-2"><MockBadge compact /><ApiHealthIndicator /></div>}
    </div>
  </header>;
}
