"use client";

import type { GuardianVisualState } from "@/lib/guardian-visual-state";

export type { GuardianVisualState };

const STATE_CONFIG: Record<
  GuardianVisualState,
  {
    label: string;
    ringClass: string;
    badgeClass: string;
    stroke: string;
    animateSpin?: boolean;
    animatePulse?: boolean;
  }
> = {
  INITIALIZING: {
    label: "Đang khởi tạo",
    ringClass: "border-blue-200 bg-blue-50/70",
    badgeClass: "bg-[#F8FAFF] text-[#1D4ED8] border-[#DBEAFE]",
    stroke: "#2563EB",
    animatePulse: true,
  },
  WARMING_UP: {
    label: "Đang học baseline",
    ringClass: "border-sky-200 bg-sky-50/80",
    badgeClass: "bg-[#F0F9FF] text-[#0284C7] border-[#BAE6FD]",
    stroke: "#0284C7",
    animatePulse: true,
  },
  MONITORING: {
    label: "Đang giám sát",
    ringClass: "border-blue-200 bg-blue-50/80",
    badgeClass: "bg-[#EAF3FF] text-[#1D4ED8] border-[#BFDBFE]",
    stroke: "#2563EB",
    animatePulse: true,
  },
  ANOMALY_DETECTED: {
    label: "Phát hiện bất thường",
    ringClass: "border-red-300 bg-red-50",
    badgeClass: "bg-[#FEF2F2] text-[#B91C1C] border-[#FECACA]",
    stroke: "#EF4444",
    animatePulse: true,
  },
  INVESTIGATING: {
    label: "AI đang điều tra",
    ringClass: "border-sky-300 bg-sky-50",
    badgeClass: "bg-[#E0F2FE] text-[#0369A1] border-[#7DD3FC]",
    stroke: "#0284C7",
    animateSpin: true,
  },
  RECOVERING: {
    label: "Đang phục hồi an toàn",
    ringClass: "border-blue-300 bg-blue-50",
    badgeClass: "bg-[#DBEAFE] text-[#1D4ED8] border-[#93C5FD]",
    stroke: "#1D4ED8",
    animateSpin: true,
  },
  WAITING_APPROVAL: {
    label: "Cần bạn xác nhận",
    ringClass: "border-amber-200 bg-amber-50",
    badgeClass: "bg-[#FFFBEB] text-[#B45309] border-[#FDE68A]",
    stroke: "#F59E0B",
  },
  VERIFIED: {
    label: "Đã xác minh phục hồi",
    ringClass: "border-emerald-200 bg-emerald-50",
    badgeClass: "bg-[#ECFDF5] text-[#047857] border-[#A7F3D0]",
    stroke: "#10B981",
  },
  DEGRADED: {
    label: "Dữ liệu cũ / Giảm năng lực",
    ringClass: "border-amber-300 bg-amber-50",
    badgeClass: "bg-[#FFFBEB] text-[#B45309] border-[#FCD34D]",
    stroke: "#F59E0B",
  },
  DISCONNECTED: {
    label: "Mất kết nối nguồn",
    ringClass: "border-red-200 bg-red-50",
    badgeClass: "bg-[#FEF2F2] text-[#B91C1C] border-[#FECACA]",
    stroke: "#EF4444",
  },
};

/**
 * FinResolve Guardian Visual Identity: Shield + AI Network SVG with all 10 truthful states.
 */
export function GuardianBadge({
  state,
  compact = false,
}: {
  state: GuardianVisualState;
  compact?: boolean;
}) {
  const cfg = STATE_CONFIG[state] ?? STATE_CONFIG.DISCONNECTED;

  return (
    <div
      className={`inline-flex items-center gap-2.5 rounded-full border px-3 py-1.5 text-xs font-semibold ${cfg.badgeClass}`}
      aria-label={`Trạng thái Guardian: ${cfg.label}`}
    >
      <span
        className={`relative flex h-6 w-6 items-center justify-center rounded-full border ${cfg.ringClass}`}
      >
        {cfg.animateSpin && (
          <span
            aria-hidden="true"
            className="fr-spin-slow absolute inset-0 rounded-full border-2 border-transparent border-t-[#2563EB]"
          />
        )}
        <svg
          viewBox="0 0 24 24"
          fill="none"
          className={`h-4 w-4 ${cfg.animatePulse ? "fr-pulse-soft" : ""}`}
          aria-hidden="true"
        >
          <path
            d="M12 2.5L4.5 5.8V11.4C4.5 16.2 7.7 20.5 12 21.8C16.3 20.5 19.5 16.2 19.5 11.4V5.8L12 2.5Z"
            stroke={cfg.stroke}
            strokeWidth="1.75"
            strokeLinecap="round"
            strokeLinejoin="round"
          />
          <circle cx="12" cy="10.2" r="1.4" fill={cfg.stroke} />
          <circle cx="9.2" cy="14" r="1.1" fill={cfg.stroke} />
          <circle cx="14.8" cy="14" r="1.1" fill={cfg.stroke} />
          <path
            d="M12 11.6L9.9 13.3M12 11.6L14.1 13.3M10.3 14H13.7"
            stroke={cfg.stroke}
            strokeWidth="1.2"
            strokeLinecap="round"
          />
        </svg>
      </span>
      {!compact && <span>{cfg.label}</span>}
    </div>
  );
}
