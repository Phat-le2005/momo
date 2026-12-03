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
  return (
    <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200/70 bg-white px-4 py-2 shadow-[0_1px_4px_rgba(15,23,42,0.04)]">
      <div className="flex min-w-0 flex-1 flex-wrap items-center gap-x-2.5 gap-y-1">
        <span
          className={`inline-flex shrink-0 items-center gap-1.5 rounded-full px-2.5 py-0.5 text-[11px] font-semibold ${
            isEnded ? "bg-slate-100 text-slate-600" : "bg-[#E11D48]/10 text-[#E11D48]"
          }`}
        >
          <span className={`h-1.5 w-1.5 rounded-full ${isEnded ? "bg-slate-400" : "bg-[#E11D48]"}`} />
          {isEnded ? "Đã kết thúc" : "Đang phát LIVE"}
        </span>
        <h1 className="truncate text-sm font-bold tracking-tight text-[#172033] sm:text-base">
          {live?.title || "FinShop LIVE"}
        </h1>
        {live?.host_name && (
          <span className="hidden text-xs text-[#64748B] xl:inline">
            · {live.host_name}
          </span>
        )}
      </div>

      {live && (
        <div className="flex shrink-0 items-center gap-2 text-xs">
          <span className="rounded-md bg-[#F5F6F9] px-2 py-1 text-[11px] font-medium text-[#64748B]">
            Phiên mô phỏng
          </span>
          {typeof live.active_participants_count === "number" && (
            <span className="inline-flex items-center gap-1 rounded-md bg-[#F5F6F9] px-2.5 py-1 font-medium text-[#172033]">
              <UsersIcon size={13} className="text-[#2563EB]" />
              <span>{live.active_participants_count}</span>
            </span>
          )}
          {typeof live.session_orders_count === "number" && (
            <span className="inline-flex items-center gap-1 rounded-md bg-[#F5F6F9] px-2.5 py-1 font-medium text-[#172033]">
              <ShoppingBagIcon size={13} className="text-[#168269]" />
              <span>{live.session_orders_count} đơn</span>
            </span>
          )}
        </div>
      )}
    </div>
  );
}
