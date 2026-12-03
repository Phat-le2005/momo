import Link from "next/link";

export const workspaceRoutes = [
  { href: "/experience", label: "Tổng quan" },
  { href: "/experience/approvals", label: "Việc cần xử lý" },
  { href: "/experience/incidents", label: "Sự cố" },
  { href: "/experience/monitoring", label: "Giám sát", related: "/experience/guardian" },
  { href: "/experience/business", label: "Giao dịch & đối soát" },
  { href: "/experience/reports", label: "Báo cáo" },
] as const;

export function activeRoute(pathname: string, href: string) {
  const path = href.split("?")[0];
  return path === "/experience" ? pathname === path : pathname === path || pathname.startsWith(path + "/");
}

export function TechnicalLinks({ pathname, guardian = false, admin = false, onNavigate }: {
  pathname: string; guardian?: boolean; admin?: boolean; onNavigate?: () => void;
}) {
  const routes = [
    { href: guardian ? "/agent-console?source=guardian" : "/agent-console?source=mission-control", label: "Agent Console" },
    { href: "/cases", label: "Case Center" },
    { href: "/demo", label: "Mission Control" },
    { href: "/live", label: "Taskforce" },
    { href: "/risks", label: "Rủi ro & chính sách" },
    { href: "/judge", label: "Judge Lab" },
    { href: "/shared-sandbox", label: "Shared Sandbox" },
    ...(admin ? [{ href: "/admin/gemini-gateway", label: "Gemini Gateway" }] : []),
  ];
  return <ul className="fr-nav-list">{routes.map(item =>
    <li key={item.href}>
      <Link href={item.href} onClick={onNavigate} aria-current={activeRoute(pathname, item.href) ? "page" : undefined}>
        {item.label}
      </Link>
    </li>)}</ul>;
}

export function FinResolveBrand({ work = false }: { work?: boolean }) {
  return <Link href={work ? "/experience" : "/"} className="fr-brand">
    <span aria-hidden="true" className="fr-brand-mark">FR</span>
    <span>FinResolve<span className="fr-brand-extension"> AI</span></span>
  </Link>;
}
