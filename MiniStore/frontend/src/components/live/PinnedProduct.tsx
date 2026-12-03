"use client";

import type { LiveProductItemDTO } from "@/lib/commerce-api";
import { formatCountdown, formatVnd } from "@/lib/commerce-utils";
import { getDisplayLivePricing } from "@/lib/live-helpers";
import { CartPlusIcon, ClockIcon, PinIcon } from "@/components/live/LiveIcons";

export function PinnedProduct({
  item,
  nowMs,
  disabled,
  adding,
  onQuickBuy,
  onAddCart,
  compact = false,
}: {
  item: LiveProductItemDTO;
  nowMs: number;
  disabled: boolean;
  adding: boolean;
  onQuickBuy: (item: LiveProductItemDTO) => void;
  onAddCart: (item: LiveProductItemDTO) => void;
  compact?: boolean;
}) {
  const pricing = getDisplayLivePricing(item, nowMs);
  const outOfStock = item.available_qty <= 0;
  const actionDisabled = disabled || outOfStock;

  if (compact) {
    return (
      <div className="flex items-center gap-3 rounded-xl border border-slate-200 bg-white p-2.5 shadow-sm">
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img
          src={item.image_url}
          alt={item.product_title}
          className="h-14 w-14 shrink-0 rounded-lg bg-[#F5F6F9] object-cover"
        />
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-1.5">
            <span className="inline-flex items-center gap-1 rounded bg-[#2563EB]/10 px-1.5 py-0.5 text-[10px] font-semibold text-[#2563EB]">
              <PinIcon size={10} />
              Đang ghim
            </span>
            {pricing.flashActive && item.flash_sale_ends_at && (
              <span className="inline-flex items-center gap-1 font-mono text-[10px] font-semibold text-[#E11D48]">
                <ClockIcon size={10} />
                {formatCountdown(item.flash_sale_ends_at, nowMs)}
              </span>
            )}
          </div>
          <p className="mt-0.5 truncate text-xs font-semibold text-[#172033]">
            {item.product_title}
          </p>
          <div className="mt-0.5 flex items-baseline gap-1.5">
            <span className="text-sm font-bold text-[#E11D48]">
              {formatVnd(pricing.priceVnd)}
            </span>
            {pricing.originalPriceVnd && (
              <span className="text-[11px] text-[#64748B] line-through">
                {formatVnd(pricing.originalPriceVnd)}
              </span>
            )}
            <span className="text-[11px] text-[#64748B]">
              · {outOfStock ? "Hết hàng" : `Còn ${item.available_qty}`}
            </span>
          </div>
        </div>
        <button
          type="button"
          disabled={actionDisabled}
          onClick={() => onQuickBuy(item)}
          className="shrink-0 rounded-lg bg-[#2563EB] px-3 py-2 text-xs font-semibold text-white transition-colors hover:bg-[#1D4ED8] disabled:cursor-not-allowed disabled:bg-slate-200 disabled:text-slate-400"
        >
          Mua ngay
        </button>
      </div>
    );
  }

  return (
    <article
      aria-label="Sản phẩm đang ghim"
      className="rounded-xl border border-[#2563EB]/25 bg-[#2563EB]/[0.03] p-3"
    >
      <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
        <span className="inline-flex items-center gap-1 rounded-md bg-[#2563EB] px-2 py-0.5 text-[11px] font-semibold text-white">
          <PinIcon size={12} />
          Đang ghim
        </span>
        {pricing.flashActive && item.flash_sale_ends_at && (
          <span
            className="inline-flex items-center gap-1 rounded-md bg-[#E11D48]/10 px-2 py-0.5 font-mono text-[11px] font-semibold text-[#E11D48]"
            aria-label="Thời gian còn lại của Flash Sale"
          >
            <ClockIcon size={12} />
            {formatCountdown(item.flash_sale_ends_at, nowMs)}
          </span>
        )}
      </div>

      <div className="flex items-start gap-3">
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img
          src={item.image_url}
          alt={item.product_title}
          className="h-20 w-20 shrink-0 rounded-lg border border-slate-200/70 bg-white object-cover"
        />
        <div className="min-w-0 flex-1">
          <h3 className="line-clamp-2 text-sm font-bold leading-snug text-[#172033]">
            {item.product_title}
          </h3>
          <p className="mt-0.5 truncate text-xs text-[#64748B]">{item.variant_title}</p>
          <div className="mt-1.5 flex flex-wrap items-baseline gap-1.5">
            <span className="text-base font-bold text-[#E11D48]">
              {formatVnd(pricing.priceVnd)}
            </span>
            {pricing.originalPriceVnd && (
              <span className="text-xs text-[#64748B] line-through">
                {formatVnd(pricing.originalPriceVnd)}
              </span>
            )}
            {pricing.discountBadge && (
              <span className="rounded bg-[#E11D48]/10 px-1.5 py-0.5 text-[10px] font-bold text-[#E11D48]">
                {pricing.discountBadge}
              </span>
            )}
          </div>
          <p className={`mt-1 text-[11px] font-medium ${outOfStock ? "text-[#E11D48]" : "text-[#168269]"}`}>
            {outOfStock ? "Tạm hết hàng" : `Còn ${item.available_qty} sản phẩm`}
          </p>
        </div>
      </div>

      <div className="mt-3 grid grid-cols-2 gap-2">
        <button
          type="button"
          disabled={actionDisabled || adding}
          onClick={() => onAddCart(item)}
          className="inline-flex h-9 items-center justify-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 text-xs font-semibold text-[#172033] transition-colors duration-150 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50"
        >
          <CartPlusIcon size={14} />
          <span>{adding ? "Đang thêm..." : "Thêm vào giỏ"}</span>
        </button>
        <button
          type="button"
          disabled={actionDisabled}
          onClick={() => onQuickBuy(item)}
          className="inline-flex h-9 items-center justify-center rounded-lg bg-[#2563EB] px-3 text-xs font-semibold text-white transition-colors duration-150 hover:bg-[#1D4ED8] disabled:cursor-not-allowed disabled:bg-slate-200 disabled:text-slate-400"
        >
          Mua ngay
        </button>
      </div>
    </article>
  );
}
