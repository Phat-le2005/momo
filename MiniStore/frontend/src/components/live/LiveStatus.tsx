"use client";

import type { LiveConnectionState } from "@/hooks/useLivePolling";
import type { LiveToastMessage } from "@/hooks/useLiveSession";
import { AlertTriangleIcon, CheckCircleIcon, CloseIcon, RefreshIcon, WifiOffIcon } from "@/components/live/LiveIcons";

export function LiveConnectionBanner({
  state,
  onRetry,
}: {
  state: LiveConnectionState;
  onRetry: () => void;
}) {
  if (state === "connected" || state === "connecting") return null;
  const isOffline = state === "offline";
  return (
    <div
      role="status"
      aria-live="polite"
      className={`flex flex-wrap items-center justify-between gap-2 rounded-xl border px-3.5 py-2 text-xs font-medium ${
        isOffline
          ? "border-rose-200 bg-rose-50 text-rose-800"
          : "border-amber-200 bg-amber-50 text-amber-900"
      }`}
    >
      <span className="inline-flex items-center gap-2">
        <WifiOffIcon size={15} />
        {isOffline
          ? "Mất kết nối đồng bộ phiên LIVE. Dữ liệu giá và tồn kho có thể chưa mới nhất."
          : "Đang kết nối lại để đồng bộ bình luận, giá ưu đãi và tồn kho..."}
      </span>
      <button
        type="button"
        onClick={onRetry}
        className="inline-flex items-center gap-1 rounded-lg border border-current/25 bg-white px-2.5 py-1 text-xs font-semibold transition-colors hover:bg-slate-50"
      >
        <RefreshIcon size={13} />
        Thử lại
      </button>
    </div>
  );
}

export function LiveEndedBanner() {
  return (
    <div
      role="status"
      className="flex items-center gap-2 rounded-xl border border-slate-200 bg-slate-100 px-3.5 py-2.5 text-xs font-medium text-slate-700"
    >
      <AlertTriangleIcon size={16} className="shrink-0 text-amber-600" />
      <span>
        Phiên LIVE đã kết thúc. Bạn vẫn có thể xem lại danh sách sản phẩm nhưng các ưu đãi và đặt mua nhanh theo phiên không còn hiệu lực.
      </span>
    </div>
  );
}

export function LiveToast({
  toast,
  onDismiss,
}: {
  toast: LiveToastMessage | null;
  onDismiss: () => void;
}) {
  if (!toast) return null;
  const styles =
    toast.tone === "success"
      ? "border-emerald-200 bg-white text-[#172033] shadow-lg"
      : toast.tone === "warning"
        ? "border-amber-200 bg-amber-50 text-amber-950 shadow-lg"
        : "border-rose-200 bg-rose-50 text-rose-900 shadow-lg";

  return (
    <div
      role={toast.tone === "error" ? "alert" : "status"}
      aria-live="polite"
      className={`fixed right-4 bottom-20 z-50 flex max-w-sm items-start gap-2.5 rounded-xl border px-3.5 py-2.5 text-xs font-medium transition-all duration-200 lg:bottom-5 ${styles}`}
    >
      {toast.tone === "success" ? (
        <CheckCircleIcon size={16} className="mt-0.5 shrink-0 text-[#168269]" />
      ) : (
        <AlertTriangleIcon
          size={16}
          className={`mt-0.5 shrink-0 ${toast.tone === "warning" ? "text-amber-600" : "text-[#E11D48]"}`}
        />
      )}
      <p className="flex-1 leading-relaxed">{toast.text}</p>
      <button
        type="button"
        onClick={onDismiss}
        aria-label="Đóng thông báo"
        className="rounded-md p-0.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
      >
        <CloseIcon size={14} />
      </button>
    </div>
  );
}
