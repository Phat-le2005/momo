"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { GuardianFocusMode } from "@/components/GuardianFocusMode";
import { FinResolveBrand, TechnicalLinks, activeRoute, workspaceRoutes } from "@/components/WorkspaceNavigation";
import { useExperienceSession } from "@/providers/ExperienceSessionProvider";

const sourceNames: Record<string, string> = {
  CONNECTED: "Nguồn đã kết nối",
  READ_ONLY_PREVIEW: "Phiên chỉ xem",
  UNCONFIGURED: "Nguồn chưa cấu hình",
  DISCONNECTED: "Nguồn mất kết nối",
};

function Modal({ label, drawer = false, onClose, children }: {
  label: string; drawer?: boolean; onClose: () => void; children: ReactNode;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const dialog = ref.current;
    dialog?.showModal();
    return () => {
      if (dialog?.open) dialog.close();
    };
  }, []);
  return <dialog ref={ref} className={"fr-dialog" + (drawer ? " fr-drawer" : "")} aria-label={label} onClose={onClose}>
    {children}
  </dialog>;
}

export function ExperienceShell({ children }: { children: ReactNode }) {
  const pathname = usePathname() || "/experience";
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
  const canOperate = role === "CONTROLLER" && !isReadOnlyPreview;
  const preview = role === "READ_ONLY_PREVIEW" || isReadOnlyPreview;
  const source = overview?.guardian.connectivity_status ?? bootstrap?.sandbox.connectivity_status;
  const title = pathname.startsWith("/experience/sandbox") ? "Phòng thử nghiệm"
    : pathname.startsWith("/experience/guardian") ? "AI Guardian"
    : workspaceRoutes.find(item => activeRoute(pathname, item.href))?.label ?? "Không gian vận hành";
  const pageOwnHeading = pathname === "/experience" || pathname.startsWith("/experience/sandbox") ||
    pathname.startsWith("/experience/business/orders/") || pathname.startsWith("/experience/incidents/") || pathname === "/experience/business/caro";

  function nav(onNavigate?: () => void) {
    return <nav className="fr-nav" aria-label="Điều hướng FinResolve">
      <ul className="fr-nav-list">{workspaceRoutes.map(item => (
        <li key={item.href}><Link href={item.href} onClick={onNavigate}
          aria-current={activeRoute(pathname, item.href) ? "page" : undefined}
          data-active={"related" in item && activeRoute(pathname, item.related)}>
          {item.label}
        </Link></li>
      ))}</ul>
      <div className="fr-nav-sub">
        <ul className="fr-nav-list">
          <li><Link onClick={onNavigate} href="/experience/guardian" aria-current={activeRoute(pathname,"/experience/guardian") ? "page" : undefined}>AI Guardian</Link></li>
          <li><Link onClick={onNavigate} href="/experience/sandbox" aria-current={activeRoute(pathname,"/experience/sandbox") ? "page" : undefined}>Phòng thử nghiệm</Link></li>
          <li><Link onClick={onNavigate} href="/policies">Kho chính sách</Link></li>
          <li>
            {/* A full navigation lets the browser challenge for the platform role. */}
            <a href="/experience/operations" onClick={onNavigate}>Quản trị hệ thống</a>
          </li>
          <li><a href={storefrontUrl} target="_blank" rel="noreferrer">Mở cửa hàng FinShop <span aria-hidden="true">↗</span></a></li>
        </ul>
        <details>
          <summary>Công cụ kỹ thuật</summary>
          <TechnicalLinks pathname={pathname} guardian admin={canOperate} onNavigate={onNavigate} />
        </details>
      </div>
    </nav>;
  }

  const closeOperator = () => {
    setOperatorTokenInput("");
    setOperatorModalOpen(false);
  };

  return <div className="fr-workspace">
    <a className="fr-skip" href="#main">Đến nội dung chính</a>
    {focusMode && <GuardianFocusMode overview={overview} snapshot={visualSnapshot} storefrontUrl={storefrontUrl}
      isReadOnlyPreview={!canOperate} scanning={scanning} onScanNow={scanNow}
      onOpenOperatorModal={() => { setFocusMode(false); setOperatorModalOpen(true); }}
      onExit={() => setFocusMode(false)} onSelectAnomaly={item => {
        setFocusMode(false);
        router.push("/experience/incidents/" + encodeURIComponent(item.id));
      }} />}
    {toasts.length > 0 && <div aria-live="polite" className="fixed bottom-4 right-4 z-50 flex w-80 max-w-[calc(100vw-2rem)] flex-col gap-2">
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
        {envName} · {source ? sourceNames[source] ?? "Cần kiểm tra nguồn" : "Đang kiểm tra nguồn"}
      </p>
      {nav(() => setMobileMenuOpen(false))}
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
    {operatorModalOpen && <Modal label="Kích hoạt quyền điều khiển Operator" onClose={closeOperator}>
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
        <div className="fr-rail-context">
          <div>{envName}</div>
          <p className="fr-connection mt-1" data-state={source}>
            {source ? sourceNames[source] ?? "Cần kiểm tra nguồn" : "Đang kiểm tra nguồn"}
          </p>
        </div>
      </aside>
      <div className="fr-content">
        <header className="fr-toolbar">
          <div className="fr-toolbar-title">
            <button type="button" className="fr-button fr-menu-toggle" aria-label="Mở menu điều hướng"
              aria-haspopup="dialog" aria-expanded={mobileMenuOpen} onClick={() => setMobileMenuOpen(true)}>Menu</button>
            <span>{title}</span>
          </div>
          <div className="fr-toolbar-actions">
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
          </div>
        </header>
        {error && <div role="alert" className="fr-panel mx-4 mt-4 flex flex-wrap items-center justify-between gap-3 border-red-200! bg-red-50! px-4 py-3 text-sm text-red-900 sm:mx-6">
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
