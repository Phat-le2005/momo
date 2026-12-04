"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { Suspense, useEffect, useRef, useState, type ReactNode } from "react";
import { GuardianFocusMode } from "@/components/GuardianFocusMode";
import { FinResolveBrand, NavIcon, TechnicalLinks, activeRoute, workspaceRoutes } from "@/components/WorkspaceNavigation";
import { useExperienceSession } from "@/providers/ExperienceSessionProvider";
import { PortalSignOut } from "@/components/auth/PortalSignOut";
import { ReturnToWorkspace, WorkspaceReturnLink } from "@/components/WorkspaceReturnLink";
import { toolWithReturnPath } from "@/lib/workspace-navigation";
import { IS_PRODUCTION_UI } from "@/lib/runtime-mode";

const sourceNames: Record<string, string> = {
  CONNECTED: "Nguồn đã kết nối",
  READ_ONLY_PREVIEW: "Phiên chỉ xem",
  UNCONFIGURED: "Nguồn chưa cấu hình",
  DISCONNECTED: "Nguồn mất kết nối",
};

const secondaryRoutes = [
  { href: "/experience/monitoring", label: "Giám sát", icon: "monitoring" as const },
  { href: "/experience/guardian", label: "AI Guardian", icon: "guardian" as const },
  ...(!IS_PRODUCTION_UI ? [
    { href: "/experience/sandbox", label: "Phòng thử nghiệm", icon: "sandbox" as const },
  ] : []),
  { href: "/policies", label: "Kho chính sách", icon: "policies" as const },
] as const;

function Modal({ label, drawer = false, onClose, children }: {
  label: string; drawer?: boolean; onClose: () => void; children: ReactNode;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const dialog = ref.current;
    if (dialog && !dialog.open) dialog.showModal();
  }, []);
  return <dialog ref={ref} className={"fr-dialog" + (drawer ? " fr-drawer" : "")} aria-label={label} onClose={onClose}>
    {children}
  </dialog>;
}

export function ExperienceShell({ children, platform }: { children: ReactNode; platform: boolean }) {
  const pathname = usePathname() || "/experience";
  const isSandbox = pathname === "/experience/sandbox";
  const router = useRouter();
  const { loading, error, bootstrap, overview, scanning, resetting, toasts, dismissToast, scanNow,
    resetSandbox, retryBootstrap, activateOperatorControl, isReadOnlyPreview, storefrontUrl,
    envName, visualSnapshot, focusMode, setFocusMode } = useExperienceSession();

  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const [confirmResetOpen, setConfirmResetOpen] = useState(false);
  const [operatorModalOpen, setOperatorModalOpen] = useState(false);
  const [operatorTokenInput, setOperatorTokenInput] = useState("");
  const [activatingOperator, setActivatingOperator] = useState(false);
  const sessionMenu = useRef<HTMLDetailsElement>(null);
  const role = bootstrap?.session.workspace_role ?? overview?.workspace_role;
  const canOperate = !platform && role === "CONTROLLER" && !isReadOnlyPreview;
  const preview = role === "READ_ONLY_PREVIEW" || isReadOnlyPreview;
  const source = overview?.guardian.connectivity_status ?? bootstrap?.sandbox.connectivity_status;
  const title = platform ? "Quản trị hệ thống"
    : pathname.startsWith("/experience/incidents") ? "Sự cố"
    : [...workspaceRoutes, ...secondaryRoutes].find(item => activeRoute(pathname, item.href))?.label ?? "Không gian vận hành";
  const secondaryActive = secondaryRoutes.some(item => activeRoute(pathname, item.href));
  const pageOwnHeading = platform || pathname === "/experience" || pathname.startsWith("/experience/sandbox") ||
    pathname.startsWith("/experience/business/orders/") || pathname.startsWith("/experience/incidents/") || pathname === "/experience/business/caro";

  function nav(onNavigate?: () => void) {
    return (
      <nav className="fr-nav" aria-label="Điều hướng FinResolve">
        <div>
          <div className="fr-nav-label">Vận hành</div>
          <ul className="fr-nav-list">
            {workspaceRoutes.map((item) => (
              <li key={item.href}>
                <Link
                  href={item.href}
                  onClick={onNavigate}
                  aria-current={activeRoute(pathname, item.href) ? "page" : undefined}
                  data-active={"related" in item && activeRoute(pathname, item.related)}
                >
                  <NavIcon name={item.icon} />
                  <span>{item.label}</span>
                </Link>
              </li>
            ))}
          </ul>
        </div>
        <div className="fr-nav-sub">
          <div className="fr-nav-label">Mở rộng</div>
          <details key={secondaryActive ? "secondary" : "primary"} open={secondaryActive}>
            <summary>
              <span className="inline-flex items-center gap-2.5">
                <NavIcon name="tools" />
                <span>Thêm công cụ</span>
              </span>
              <svg
                viewBox="0 0 16 16"
                fill="none"
                stroke="currentColor"
                strokeWidth="1.8"
                strokeLinecap="round"
                strokeLinejoin="round"
                className="fr-nav-chevron"
                aria-hidden="true"
              >
                <path d="m6 4 4 4-4 4" />
              </svg>
            </summary>
            <ul className="fr-nav-list">
              {secondaryRoutes.map((item) => {
                const sandboxLink = item.icon === "sandbox";
                return (
                  <li key={item.href}>
                    <Link
                      href={sandboxLink && !isSandbox ? toolWithReturnPath(item.href, pathname) : item.href}
                      onClick={(event) => {
                        if (sandboxLink && isSandbox) event.preventDefault();
                        onNavigate?.();
                      }}
                      aria-current={activeRoute(pathname, item.href) ? "page" : undefined}
                    >
                      <NavIcon name={item.icon} />
                      <span>{item.label}</span>
                    </Link>
                  </li>
                );
              })}
            </ul>
            <TechnicalLinks pathname={pathname} returnTo={pathname} onNavigate={onNavigate} />
          </details>
          <ul className="fr-nav-list">
            <li>
              <Link
                href="/experience/operations"
                onClick={onNavigate}
                aria-current={platform ? "page" : undefined}
              >
                <NavIcon name="operations" />
                <span>Quản trị hệ thống</span>
              </Link>
            </li>
          </ul>
        </div>
      </nav>
    );
  }

  const closeOperator = () => {
    setOperatorTokenInput("");
    setOperatorModalOpen(false);
  };

  return <div className="fr-workspace">
    <a className="fr-skip" href="#main">Đến nội dung chính</a>
    {!platform && focusMode && <GuardianFocusMode overview={overview} snapshot={visualSnapshot} storefrontUrl={storefrontUrl}
      isReadOnlyPreview={!canOperate} scanning={scanning} onScanNow={scanNow}
      onOpenOperatorModal={() => { setFocusMode(false); setOperatorModalOpen(true); }}
      onExit={() => setFocusMode(false)} onSelectAnomaly={item => {
        setFocusMode(false);
        router.push("/experience/incidents/" + encodeURIComponent(item.id));
      }} />}
    {!platform && toasts.length > 0 && <div aria-live="polite" className="fixed bottom-4 right-4 z-50 flex w-80 max-w-[calc(100vw-2rem)] flex-col gap-2">
      {toasts.map(toast => <div key={toast.id} className="fr-panel fr-panel-pad flex items-start justify-between gap-3 shadow-lg">
        <div><p className="font-semibold">{toast.title}</p>{toast.detail && <p className="fr-explainer">{toast.detail}</p>}</div>
        <button type="button" aria-label="Đóng thông báo" className="fr-button" onClick={() => dismissToast(toast.id)}>Đóng</button>
      </div>)}
    </div>}
    {mobileMenuOpen && <Modal label="Điều hướng FinResolve" drawer onClose={() => setMobileMenuOpen(false)}>
      <div className="mb-3 flex items-center justify-between gap-3">
        <FinResolveBrand work />
        <button type="button" className="fr-button" onClick={() => setMobileMenuOpen(false)}>Đóng menu</button>
      </div>
      <p className="mb-5 text-sm text-slate-600">
        {platform ? "Quản trị nền tảng" : `${envName} · ${source ? sourceNames[source] ?? "Cần kiểm tra nguồn" : "Đang kiểm tra nguồn"}`}
      </p>
      {nav(() => setMobileMenuOpen(false))}
      <a className="fr-button mt-4" href={storefrontUrl} target="_blank" rel="noreferrer">Mở FinShop <span aria-hidden="true">↗</span></a>
    </Modal>}
    {confirmResetOpen && canOperate && <Modal label="Xác nhận reset phiên" onClose={() => setConfirmResetOpen(false)}>
      <h2 className="fr-section-heading">Reset phiên trải nghiệm?</h2>
      <p className="fr-explainer mt-2">Chỉ đặt lại phiên đang mở và tăng phiên bản dữ liệu. Lịch sử bảo vệ đã ghi nhận và các phiên khác được giữ lại.</p>
      <div className="mt-5 flex justify-end gap-2">
        <button type="button" onClick={() => setConfirmResetOpen(false)} className="fr-button">Hủy bỏ</button>
        <button type="button" disabled={resetting} className="fr-button fr-primary" onClick={async () => {
          setConfirmResetOpen(false);
          await resetSandbox();
          router.push("/experience");
        }}>{resetting ? "Đang reset..." : "Xác nhận reset"}</button>
      </div>
    </Modal>}
    {!platform && operatorModalOpen && <Modal label="Kích hoạt quyền điều khiển Operator" onClose={closeOperator}>
      <h2 className="fr-section-heading">Kích hoạt quyền Operator</h2>
      <form className="mt-3" onSubmit={async event => {
        event.preventDefault();
        if (activatingOperator || !operatorTokenInput.trim()) return;
        setActivatingOperator(true);
        try { if (await activateOperatorControl(operatorTokenInput)) closeOperator(); }
        finally { setActivatingOperator(false); }
      }}>
        <label className="block text-sm font-semibold" htmlFor="operator-token">Mã Operator</label>
        <input id="operator-token" type="password" autoComplete="off" value={operatorTokenInput}
          onChange={event => setOperatorTokenInput(event.target.value)} placeholder="Nhập X-Operator-Token..."
          className="mt-2 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm" />
        <div className="mt-4 flex justify-end gap-2">
          <button type="button" className="fr-button" onClick={closeOperator}>Đóng</button>
          <button type="submit" disabled={activatingOperator || !operatorTokenInput.trim()} className="fr-button fr-primary">
            {activatingOperator ? "Đang xác nhận..." : "Kích hoạt"}
          </button>
        </div>
      </form>
    </Modal>}
    <div className="fr-frame">
      <aside className="fr-rail">
        <FinResolveBrand work />
        {nav()}
        <div className="fr-rail-context space-y-2.5">
          {!platform && (
            <div className="flex items-start gap-2">
              <span
                className={`mt-1 h-2 w-2 shrink-0 rounded-full ${
                  source === "CONNECTED"
                    ? "bg-emerald-500"
                    : source === "DISCONNECTED"
                      ? "bg-rose-500"
                      : "bg-amber-500"
                }`}
              />
              <div className="min-w-0">
                <div className="truncate font-semibold text-[#161326]">{envName}</div>
                <div className="text-[11px] text-[#6d6682]">
                  {source ? sourceNames[source] ?? "Cần kiểm tra nguồn" : "Đang kiểm tra nguồn"}
                </div>
              </div>
            </div>
          )}
          <a
            className="flex w-full items-center justify-center gap-1.5 rounded-lg border border-[#E7D8E5] bg-white px-3 py-1.5 text-xs font-semibold text-[#8F0057] transition-colors hover:border-[#D6A4C1] hover:bg-[#FDF1F7]"
            href={storefrontUrl}
            target="_blank"
            rel="noreferrer"
          >
            Mở FinShop <span aria-hidden="true">↗</span>
          </a>
        </div>
      </aside>
      <div className="fr-content">
        <header className={isSandbox ? "fr-toolbar fr-tool-toolbar" : "fr-toolbar"}>
          <div className="fr-toolbar-title">
            <button type="button" className="fr-button fr-menu-toggle" aria-label="Mở menu điều hướng"
              aria-haspopup="dialog" aria-expanded={mobileMenuOpen} onClick={() => setMobileMenuOpen(true)}>Menu</button>
            {isSandbox && <Suspense fallback={<ReturnToWorkspace />}>
              <WorkspaceReturnLink currentTool="/experience/sandbox" />
            </Suspense>}
            <span>{title}</span>
          </div>
          {platform && <div className="fr-toolbar-actions"><PortalSignOut /></div>}
          {!platform && <div className="fr-toolbar-actions">
            <PortalSignOut />
            {preview && <button type="button" className="fr-button" onClick={() => setOperatorModalOpen(true)}>Kích hoạt Operator</button>}
            {canOperate && <button type="button" className="fr-button" disabled={scanning || loading} onClick={() => void scanNow()}>
              {scanning ? "Đang quét..." : "Quét ngay"}
            </button>}
            <details className="fr-context-menu" ref={sessionMenu}>
              <summary className="fr-button">Tùy chọn phiên</summary>
              <div className="fr-nav-list">
                <button type="button" onClick={() => {
                  sessionMenu.current?.removeAttribute("open");
                  setFocusMode(true);
                }}>Chế độ trình diễn (Focus)</button>
                {canOperate && <button type="button" className="text-red-700!" disabled={resetting || loading}
                  onClick={() => setConfirmResetOpen(true)}>Reset phiên</button>}
              </div>
            </details>
          </div>}
        </header>
        {!platform && error && pathname !== "/experience" && <div role="alert" className="fr-panel mx-4 mt-4 flex flex-wrap items-center justify-between gap-3 border-red-200! bg-red-50! px-4 py-3 text-sm text-red-900 sm:mx-6">
          <span>{error}</span>
          <button type="button" className="fr-button" onClick={() => void retryBootstrap()}>Kết nối lại</button>
        </div>}
        <main id="main" className="fr-main" tabIndex={-1}>
          {!pageOwnHeading && <div className="fr-page-header"><h1>{title}</h1></div>}
          {children}
        </main>
      </div>
    </div>
  </div>;
}
