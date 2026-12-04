import Link from "next/link";
import { toolWithReturnPath } from "@/lib/workspace-navigation";
import type { ReactNode } from "react";

export type NavIconKey =
  | "overview"
  | "approvals"
  | "business"
  | "reports"
  | "monitoring"
  | "guardian"
  | "sandbox"
  | "policies"
  | "console"
  | "mission"
  | "operations"
  | "tools";

export function NavIcon({ name, className = "fr-nav-icon" }: { name: NavIconKey; className?: string }): ReactNode {
  const common = {
    viewBox: "0 0 20 20",
    fill: "none",
    stroke: "currentColor",
    strokeWidth: 1.75,
    strokeLinecap: "round" as const,
    strokeLinejoin: "round" as const,
    className,
    "aria-hidden": true as const,
  };
  switch (name) {
    case "overview":
      return (
        <svg {...common}>
          <rect x="3" y="3" width="6" height="6" rx="1.5" />
          <rect x="11" y="3" width="6" height="6" rx="1.5" />
          <rect x="3" y="11" width="6" height="6" rx="1.5" />
          <rect x="11" y="11" width="6" height="6" rx="1.5" />
        </svg>
      );
    case "approvals":
      return (
        <svg {...common}>
          <path d="M4 5.5A1.5 1.5 0 0 1 5.5 4h9A1.5 1.5 0 0 1 16 5.5v9a1.5 1.5 0 0 1-1.5 1.5h-9A1.5 1.5 0 0 1 4 14.5v-9Z" />
          <path d="m7.2 10.2 1.9 1.9 3.8-4.1" />
        </svg>
      );
    case "business":
      return (
        <svg {...common}>
          <path d="M4 6.5h12M4 10.5h12M4 14.5h7" />
          <circle cx="14.5" cy="14.5" r="2" />
        </svg>
      );
    case "reports":
      return (
        <svg {...common}>
          <path d="M4 16h12" />
          <path d="M6.5 16v-5M10 16V7M13.5 16v-3" />
        </svg>
      );
    case "monitoring":
      return (
        <svg {...common}>
          <path d="M2.5 10.5h3l2-5 3 9 2-4h5" />
        </svg>
      );
    case "guardian":
      return (
        <svg {...common}>
          <path d="M10 2.8 15.8 5v4.6c0 3.7-2.5 6.4-5.8 7.6-3.3-1.2-5.8-3.9-5.8-7.6V5L10 2.8Z" />
          <path d="m7.8 10 1.5 1.5 3-3.2" />
        </svg>
      );
    case "sandbox":
      return (
        <svg {...common}>
          <path d="M8 3.5h4M8.5 3.5v4.3l-3.6 6.1A1.6 1.6 0 0 0 6.3 16.5h7.4a1.6 1.6 0 0 0 1.4-2.6l-3.6-6.1V3.5" />
        </svg>
      );
    case "policies":
      return (
        <svg {...common}>
          <path d="M4.5 4.2A1.7 1.7 0 0 1 6.2 2.5h9.3v13.5H6.2a1.7 1.7 0 0 0-1.7 1.7V4.2Z" />
          <path d="M4.5 15.8A1.7 1.7 0 0 1 6.2 14h9.3" />
        </svg>
      );
    case "console":
      return (
        <svg {...common}>
          <rect x="3" y="4" width="14" height="12" rx="2" />
          <path d="m6.5 8.2 2.2 1.8-2.2 1.8M10.5 11.8h3" />
        </svg>
      );
    case "mission":
      return (
        <svg {...common}>
          <circle cx="10" cy="10" r="6.8" />
          <circle cx="10" cy="10" r="3" />
          <path d="M10 10 14.5 5.5" />
        </svg>
      );
    case "operations":
      return (
        <svg {...common}>
          <path d="M4 6h12M4 10h12M4 14h12" />
          <circle cx="7.5" cy="6" r="1.5" fill="currentColor" stroke="none" />
          <circle cx="13" cy="10" r="1.5" fill="currentColor" stroke="none" />
          <circle cx="9" cy="14" r="1.5" fill="currentColor" stroke="none" />
        </svg>
      );
    case "tools":
      return (
        <svg {...common}>
          <path d="M3.5 6.5 10 3l6.5 3.5L10 10 3.5 6.5Z" />
          <path d="m3.5 10 6.5 3.5 6.5-3.5M3.5 13.5 10 17l6.5-3.5" />
        </svg>
      );
  }
}

export const workspaceRoutes = [
  { href: "/experience", label: "Tổng quan", icon: "overview" as const },
  { href: "/experience/approvals", label: "Việc cần xử lý", related: "/experience/incidents", icon: "approvals" as const },
  { href: "/experience/business", label: "Giao dịch", icon: "business" as const },
  { href: "/experience/reports", label: "Báo cáo", icon: "reports" as const },
] as const;

export function activeRoute(pathname: string, href: string) {
  const path = href.split("?")[0];
  return path === "/experience" ? pathname === path : pathname === path || pathname.startsWith(path + "/");
}

export function TechnicalLinks({ pathname, onNavigate, returnTo }: {
  pathname: string; onNavigate?: () => void; returnTo?: string;
}) {
  const routes = [
    {
      href: "/demo?tab=agent-console&source=mission-control",
      label: "Agent Console",
      icon: "console" as const,
    },
    { href: "/demo?tab=mission-control", label: "Mission Control", icon: "mission" as const },
  ];
  return (
    <ul className="fr-nav-list">
      {routes.map((item) => (
        <li key={item.href}>
          <Link
            href={toolWithReturnPath(item.href, returnTo)}
            onClick={onNavigate}
            aria-current={activeRoute(pathname, item.href) ? "page" : undefined}
          >
            <NavIcon name={item.icon} />
            <span>{item.label}</span>
          </Link>
        </li>
      ))}
    </ul>
  );
}

export function FinResolveBrand({ work = false }: { work?: boolean }) {
  return (
    <Link href={work ? "/experience" : "/"} className="fr-brand">
      <span aria-hidden="true" className="fr-brand-mark">
        FR
      </span>
      <span>
        FinResolve<span className="fr-brand-extension"> AI</span>
      </span>
    </Link>
  );
}
