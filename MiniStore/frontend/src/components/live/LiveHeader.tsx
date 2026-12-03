"use client";

import type { LiveSessionDTO } from "@/lib/commerce-api";
import { ShoppingBagIcon, UsersIcon } from "@/components/live/LiveIcons";

export function LiveHeader({
  live,
  isEnded,
}: {
  live: LiveSessionDTO | null;
  isEnded: boolean;
}) {
  const statusLabel = !live
    ? "Đang tải phiên"
    : isEnded
      ? "Đã kết thúc"
      : live.status.toUpperCase() === "LIVE" || live.status.toUpperCase() === "ACTIVE"
        ? "Đang phát LIVE"
        : live.status;

  return (
    <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200/80 bg-white px-4 py-2.5">
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-2">
          <span
            className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-[11px] font-semibold ${
              isEnded
                ? "bg-slate-100 text-slate-600"
                : "bg-[#E11D48]/10 text-[#E11D48]"
            }`}
          >
            <span
              className={`h-1.5 w-1.5 rounded-full ${
                isEnded ? "bg-slate-400" : "bg-[#E11D48]"
              }`}
            />
            {statusLabel}
          </span>
          <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-[#64748B]">
            Phiên mô phỏng
          </span>
          {live?.merchant_name && (
            <span className="text-xs font-medium text-[#64748B]">
              {live.merchant_name}
              {live.host_name ? ` · ${live.host_name}` : ""}
            </span>
          )}
        </div>
        <h1 className="mt-1 truncate text-base font-bold tracking-tight text-[#172033] sm:text-lg">
          {live?.title || "FinShop LIVE"}
        </h1>
      </div>

      {live && (
        <div className="flex flex-wrap items-center gap-2 text-xs text-[#64748B]">
          {typeof live.active_participants_count === "number" && (
            <span
              className="inline-flex items-center gap-1.5 rounded-lg bg-[#F5F6F9] px-2.5 py-1.5 font-medium text-[#172033]"
              title="Số tài khoản đang tham gia phiên"
            >
              <UsersIcon size={14} className="text-[#2563EB]" />
              <span>{live.active_participants_count} tài khoản tham gia</span>
            </span>
          )}
          {typeof live.session_orders_count === "number" && (
            <span
              className="inline-flex items-center gap-1.5 rounded-lg bg-[#F5F6F9] px-2.5 py-1.5 font-medium text-[#172033]"
              title="Số đơn hàng đã ghi nhận trong phiên"
            >
              <ShoppingBagIcon size={14} className="text-[#168269]" />
              <span>{live.session_orders_count} đơn trong phiên</span>
            </span>
          )}
        </div>
      )}
    </div>
  );
}
