"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useState, type ReactNode } from "react";
import { GuardianFocusMode } from "@/components/GuardianFocusMode";
import { useExperienceSession } from "@/providers/ExperienceSessionProvider";

const MANAGEMENT_NAV = [
  { href: "/experience", label: "Tổng quan", exact: true },
  { href: "/experience/business", label: "Kinh doanh", exact: false },
  { href: "/experience/monitoring", label: "Giám sát vận hành", exact: false },
  { href: "/experience/incidents", label: "Quản lý sự cố", exact: false },
  { href: "/experience/guardian", label: "AI Guardian", exact: false },
  { href: "/experience/approvals", label: "Rủi ro & Phê duyệt", exact: false },
  { href: "/experience/reports", label: "Báo cáo", exact: false },
  { href: "/policies", label: "Chính sách & tri thức", exact: false },
] as const;

const TECHNICAL_NAV = [
  { href: "/agent-console?source=guardian", label: "Agent Console" },
  { href: "/cases", label: "Case Center (Kỹ thuật)" },
  { href: "/risks", label: "Rủi ro & Chính sách" },
  { href: "/judge", label: "Judge Lab" },
  { href: "/live", label: "Mission Control" },
] as const;

function routeTitle(pathname: string): string {
  if (pathname === "/experience") return "Tổng quan điều hành";
  if (pathname.startsWith("/experience/business")) return "Quản lý kinh doanh";
  if (pathname.startsWith("/experience/monitoring")) return "Giám sát vận hành";
  if (pathname.startsWith("/experience/incidents/")) return "Chi tiết sự cố";
  if (pathname.startsWith("/experience/incidents")) return "Quản lý sự cố";
  if (pathname.startsWith("/experience/guardian")) return "AI Guardian";
  if (pathname.startsWith("/experience/approvals")) return "Rủi ro & Phê duyệt";
  if (pathname.startsWith("/experience/reports")) return "Báo cáo hiệu quả";
  if (pathname.startsWith("/experience/sandbox")) return "Phòng thử nghiệm";
  return "FinResolve Workspace";
}

function connectivityBadge(status: string): { label: string; cls: string; dot: string } {
  if (status === "CONNECTED") {
    return {
      label: "Đã kết nối",
      cls: "bg-[#ECFDF5] text-[#047857] border-[#A7F3D0]",
      dot: "bg-[#10B981]",
    };
  }
  if (status === "READ_ONLY_PREVIEW") {
    return {
      label: "Chỉ xem",
      cls: "bg-[#FFFBEB] text-[#B45309] border-[#FDE68A]",
      dot: "bg-[#F59E0B]",
    };
  }
  if (status === "UNCONFIGURED") {
    return {
      label: "Chưa cấu hình",
      cls: "bg-[#F8FAFC] text-[#475569] border-[#E2E8F0]",
      dot: "bg-[#94A3B8]",
    };
  }
  return {
    label: "Mất kết nối",
    cls: "bg-[#FEF2F2] text-[#B91C1C] border-[#FECACA]",
    dot: "bg-[#EF4444]",
  };
}

/**
 * Shared Unified Workspace Shell (Prompt 15.5 Section 4 & 9).
 * Provides consistent sidebar navigation, clean header, breadcrumb, connection badge,
 * reset/operator modals, and Focus Mode across all independent `/experience/*` routes.
 */
export function ExperienceShell({ children }: { children: ReactNode }) {
  const pathname = usePathname() || "/experience";
  const router = useRouter();
  const {
    loading,
    error,
    bootstrap,
    overview,
    scanning,
    resetting,
    toasts,
    dismissToast,
    scanNow,
    resetSandbox,
    retryBootstrap,
    activateOperatorControl,
    isReadOnlyPreview,
    storefrontUrl,
    envName,
    incidentSummary,
    visualSnapshot,
    focusMode,
    setFocusMode,
  } = useExperienceSession();

  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const [confirmResetOpen, setConfirmResetOpen] = useState(false);
  const [operatorModalOpen, setOperatorModalOpen] = useState(false);
  const [operatorTokenInput, setOperatorTokenInput] = useState("");
  const [activatingOperator, setActivatingOperator] = useState(false);

  const connStatus =
    overview?.guardian.connectivity_status ??
    bootstrap?.sandbox.connectivity_status ??
    "UNCONFIGURED";
  const conn = connectivityBadge(connStatus);
  const activeIncidentCount = incidentSummary?.counts.active ?? 0;
  const pendingApprovalCount = overview?.approvals.length ?? 0;

  const isNavActive = (href: string, exact: boolean) =>
    exact ? pathname === href : pathname === href || pathname.startsWith(`${href}/`);

  return (
    <div className="min-h-screen bg-[#F5F8FD] text-[#0F172A]">
      {/* Focus Mode Overlay (accessible from any route) */}
      {focusMode && (
        <GuardianFocusMode
          overview={overview}
          snapshot={visualSnapshot}
          storefrontUrl={storefrontUrl}
          isReadOnlyPreview={isReadOnlyPreview}
          scanning={scanning}
          onScanNow={scanNow}
          onOpenOperatorModal={() => {
            setFocusMode(false);
            setOperatorModalOpen(true);
          }}
          onExit={() => setFocusMode(false)}
          onSelectAnomaly={(a) => {
            setFocusMode(false);
            router.push(`/experience/incidents/${encodeURIComponent(a.id)}`);
          }}
        />
      )}

      {/* Toast Notifications */}
      {toasts.length > 0 && (
        <div
          aria-live="polite"
          className="fixed right-4 bottom-4 z-50 flex w-80 max-w-[calc(100vw-2rem)] flex-col gap-2"
        >
          {toasts.map((t) => (
            <div
              key={t.id}
              className="flex items-start justify-between gap-2 rounded-2xl border border-[#BFDBFE] bg-white px-4 py-3 text-xs shadow-lg"
            >
              <div>
                <p className="font-bold text-[#0B1739]">{t.title}</p>
                {t.detail && <p className="mt-0.5 text-[#475569]">{t.detail}</p>}
              </div>
              <button
                type="button"
                onClick={() => dismissToast(t.id)}
                className="text-[#94A3B8] hover:text-[#0F172A]"
                aria-label="Đóng thông báo"
              >
                ✕
              </button>
            </div>
          ))}
        </div>
      )}

      {/* Reset Confirmation Modal */}
      {confirmResetOpen && (
        <div
          role="dialog"
          aria-modal="true"
          aria-label="Xác nhận reset phiên"
          className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/40 p-4 backdrop-blur-xs"
        >
          <div className="w-full max-w-md rounded-2xl border border-[#E2E8F0] bg-white p-6 shadow-2xl">
            <h2 className="text-base font-bold text-[#0B1739]">Reset phiên trải nghiệm?</h2>
            <p className="mt-2 text-xs leading-relaxed text-[#475569]">
              Thao tác này chỉ đặt lại không gian làm việc của riêng phiên hiện tại (tăng world
              epoch) mà không làm mất lịch sử bảo vệ hoặc ảnh hưởng phiên khác.
            </p>
            <div className="mt-5 flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setConfirmResetOpen(false)}
                className="rounded-xl border border-[#E2E8F0] px-4 py-2 text-xs font-semibold text-[#475569]"
              >
                Hủy bỏ
              </button>
              <button
                type="button"
                disabled={resetting}
                onClick={async () => {
                  setConfirmResetOpen(false);
                  await resetSandbox();
                  router.push("/experience");
                }}
                className="rounded-xl bg-[#2563EB] px-4 py-2 text-xs font-semibold text-white hover:bg-[#1D4ED8] disabled:opacity-50"
              >
                {resetting ? "Đang reset..." : "Xác nhận reset"}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Operator Activation Modal */}
      {operatorModalOpen && (
        <div
          role="dialog"
          aria-modal="true"
          aria-label="Kích hoạt quyền điều khiển Operator"
          className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/40 p-4 backdrop-blur-xs"
        >
          <div className="w-full max-w-md rounded-2xl border border-[#E2E8F0] bg-white p-6 shadow-2xl">
            <h2 className="text-base font-bold text-[#0B1739]">Kích hoạt quyền Operator</h2>
            <p className="mt-1.5 text-xs text-[#64748B]">
              Nhập mã Operator do hệ thống cấp để nhận quyền quét và điều khiển sandbox dùng chung.
            </p>
            <input
              type="password"
              value={operatorTokenInput}
              onChange={(e) => setOperatorTokenInput(e.target.value)}
              placeholder="Nhập X-Operator-Token..."
              className="mt-3 w-full rounded-xl border border-[#CBD5E1] px-3 py-2 text-xs focus:border-[#2563EB] focus:outline-none"
            />
            <div className="mt-4 flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setOperatorModalOpen(false)}
                className="rounded-xl border border-[#E2E8F0] px-4 py-2 text-xs font-semibold text-[#475569]"
              >
                Đóng
              </button>
              <button
                type="button"
                disabled={activatingOperator || !operatorTokenInput.trim()}
                onClick={async () => {
                  setActivatingOperator(true);
                  const ok = await activateOperatorControl(operatorTokenInput);
                  setActivatingOperator(false);
                  if (ok) {
                    setOperatorTokenInput("");
                    setOperatorModalOpen(false);
                  }
                }}
                className="rounded-xl bg-[#2563EB] px-4 py-2 text-xs font-semibold text-white disabled:opacity-50"
              >
                {activatingOperator ? "Đang xác thực..." : "Kích hoạt"}
              </button>
            </div>
          </div>
        </div>
      )}

      <div className="flex min-h-screen">
        {/* Desktop Unified Sidebar */}
        <aside
          aria-label="Điều hướng không gian làm việc"
          className="hidden w-60 shrink-0 flex-col border-r border-[#E2E8F0] bg-white lg:flex"
        >
          <div className="border-b border-[#F1F5F9] px-5 py-4">
            <Link href="/" className="flex items-center gap-2.5">
              <span className="flex h-8 w-8 items-center justify-center rounded-xl bg-gradient-to-br from-[#2563EB] to-[#0EA5E9] text-sm font-black text-white shadow-xs">
                F
              </span>
              <div>
                <p className="text-sm font-bold text-[#0B1739]">FinResolve AI</p>
                <p className="text-[10px] font-medium text-[#64748B]">Business Guardian</p>
              </div>
            </Link>
          </div>

          <nav className="flex-1 space-y-5 overflow-y-auto px-3 py-4">
            {/* Group 1: Không gian quản lý */}
            <div>
              <p className="px-3 text-[10px] font-bold uppercase tracking-wider text-[#94A3B8]">
                Không gian quản lý
              </p>
              <ul className="mt-1.5 space-y-0.5">
                {MANAGEMENT_NAV.map((item) => {
                  const active = isNavActive(item.href, item.exact);
                  const badge =
                    item.href === "/experience/incidents" && activeIncidentCount > 0
                      ? activeIncidentCount
                      : item.href === "/experience/approvals" && pendingApprovalCount > 0
                        ? pendingApprovalCount
                        : null;
                  return (
                    <li key={item.href}>
                      <Link
                        href={item.href}
                        className={`flex items-center justify-between rounded-xl px-3 py-2 text-xs font-semibold transition ${
                          active
                            ? "bg-[#EAF3FF] text-[#1D4ED8]"
                            : "text-[#475569] hover:bg-[#F8FAFC] hover:text-[#0B1739]"
                        }`}
                      >
                        <span>{item.label}</span>
                        {badge !== null && (
                          <span className="rounded-full bg-[#2563EB] px-2 py-0.5 text-[10px] font-bold text-white">
                            {badge}
                          </span>
                        )}
                      </Link>
                    </li>
                  );
                })}
              </ul>
            </div>

            {/* Group 2: Không gian trải nghiệm */}
            <div>
              <p className="px-3 text-[10px] font-bold uppercase tracking-wider text-[#94A3B8]">
                Không gian trải nghiệm
              </p>
              <ul className="mt-1.5 space-y-0.5">
                <li>
                  <a
                    href={storefrontUrl}
                    target="_blank"
                    rel="noreferrer"
                    className="flex items-center justify-between rounded-xl px-3 py-2 text-xs font-semibold text-[#475569] hover:bg-[#F8FAFC] hover:text-[#0B1739]"
                  >
                    <span>Mở cửa hàng FinShop</span>
                    <span className="text-[10px] text-[#94A3B8]">↗</span>
                  </a>
                </li>
                <li>
                  <Link
                    href="/experience/sandbox"
                    className={`flex items-center justify-between rounded-xl px-3 py-2 text-xs font-semibold transition ${
                      isNavActive("/experience/sandbox", false)
                        ? "bg-[#EAF3FF] text-[#1D4ED8]"
                        : "text-[#475569] hover:bg-[#F8FAFC] hover:text-[#0B1739]"
                    }`}
                  >
                    <span>Phòng thử nghiệm</span>
                  </Link>
                </li>
                <li>
                  <button
                    type="button"
                    onClick={() => setFocusMode(true)}
                    className="flex w-full items-center justify-between rounded-xl px-3 py-2 text-left text-xs font-semibold text-[#475569] hover:bg-[#F8FAFC] hover:text-[#0B1739]"
                  >
                    <span>Chế độ trình diễn (Focus)</span>
                  </button>
                </li>
              </ul>
            </div>

            {/* Group 3: Công cụ chuyên sâu (collapsible) */}
            <details className="rounded-xl border border-[#F1F5F9] bg-[#F8FAFC] px-2.5 py-2">
              <summary className="cursor-pointer px-1 text-[10px] font-bold uppercase tracking-wider text-[#64748B]">
                Công cụ chuyên sâu
              </summary>
              <ul className="mt-2 space-y-0.5">
                {TECHNICAL_NAV.map((item) => (
                  <li key={item.href}>
                    <Link
                      href={item.href}
                      className="block rounded-lg px-2 py-1.5 text-[11px] font-medium text-[#475569] hover:bg-white hover:text-[#0B1739]"
                    >
                      {item.label}
                    </Link>
                  </li>
                ))}
              </ul>
            </details>
          </nav>

          <div className="border-t border-[#F1F5F9] px-4 py-3 text-[11px] text-[#64748B]">
            <p className="truncate font-semibold text-[#0B1739]">{envName}</p>
            <p className="mt-0.5 text-[10px]">
              Phiên: <span className="font-mono">{overview?.session_id?.slice(0, 12) ?? "..."}</span>
            </p>
          </div>
        </aside>

        {/* Main Content Column */}
        <div className="flex min-w-0 flex-1 flex-col">
          {/* Compact Top Header */}
          <header className="sticky top-0 z-30 flex flex-wrap items-center justify-between gap-3 border-b border-[#E2E8F0] bg-white/95 px-4 py-3 backdrop-blur-sm sm:px-6">
            <div className="flex min-w-0 items-center gap-3">
              <button
                type="button"
                onClick={() => setMobileMenuOpen((v) => !v)}
                aria-label="Mở menu điều hướng"
                className="rounded-xl border border-[#E2E8F0] px-2.5 py-1.5 text-xs font-bold text-[#334155] lg:hidden"
              >
                ☰
              </button>
              <div className="min-w-0">
                <h1 className="truncate text-base font-bold text-[#0B1739]">
                  {routeTitle(pathname)}
                </h1>
                <p className="truncate text-[11px] text-[#64748B]">{envName}</p>
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <span
                className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-[11px] font-semibold ${conn.cls}`}
              >
                <span className={`h-1.5 w-1.5 rounded-full ${conn.dot}`} />
                {conn.label}
              </span>

              {isReadOnlyPreview ? (
                <button
                  type="button"
                  onClick={() => setOperatorModalOpen(true)}
                  className="rounded-xl border border-[#BFDBFE] bg-[#EAF3FF] px-3 py-1.5 text-xs font-semibold text-[#1D4ED8]"
                >
                  Kích hoạt Operator
                </button>
              ) : (
                <>
                  <button
                    type="button"
                    disabled={scanning || loading}
                    onClick={() => void scanNow()}
                    className="rounded-xl border border-[#E2E8F0] bg-white px-3 py-1.5 text-xs font-semibold text-[#334155] hover:bg-[#F8FAFC] disabled:opacity-50"
                  >
                    {scanning ? "Đang quét..." : "Quét ngay"}
                  </button>
                  <button
                    type="button"
                    disabled={resetting || loading}
                    onClick={() => setConfirmResetOpen(true)}
                    className="rounded-xl border border-[#E2E8F0] bg-white px-3 py-1.5 text-xs font-semibold text-[#475569] hover:bg-[#F8FAFC] disabled:opacity-50"
                  >
                    Reset phiên
                  </button>
                </>
              )}
            </div>
          </header>

          {/* Mobile Drawer Navigation */}
          {mobileMenuOpen && (
            <div className="border-b border-[#E2E8F0] bg-white px-4 py-3 lg:hidden">
              <div className="flex flex-wrap gap-1.5">
                {MANAGEMENT_NAV.map((item) => (
                  <Link
                    key={item.href}
                    href={item.href}
                    onClick={() => setMobileMenuOpen(false)}
                    className={`rounded-xl px-3 py-1.5 text-xs font-semibold ${
                      isNavActive(item.href, item.exact)
                        ? "bg-[#2563EB] text-white"
                        : "bg-[#F1F5F9] text-[#334155]"
                    }`}
                  >
                    {item.label}
                  </Link>
                ))}
                <Link
                  href="/experience/sandbox"
                  onClick={() => setMobileMenuOpen(false)}
                  className="rounded-xl bg-[#F1F5F9] px-3 py-1.5 text-xs font-semibold text-[#334155]"
                >
                  Phòng thử nghiệm
                </Link>
              </div>
            </div>
          )}

          {/* Global Session Error Recovery Banner */}
          {error && (
            <div className="mx-4 mt-4 flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-[#FECACA] bg-[#FEF2F2] px-4 py-3 text-xs text-[#991B1B] sm:mx-6">
              <span>{error}</span>
              <button
                type="button"
                onClick={() => void retryBootstrap()}
                className="rounded-xl bg-[#DC2626] px-3 py-1 font-semibold text-white"
              >
                Kết nối lại
              </button>
            </div>
          )}

          {/* Route Body */}
          <main className="mx-auto w-full max-w-7xl flex-1 px-4 py-6 sm:px-6">{children}</main>
        </div>
      </div>
    </div>
  );
}
