"use client";

import type { LiveProductItemDTO } from "@/lib/commerce-api";
import { formatVnd } from "@/lib/commerce-utils";
import { getDisplayLivePricing } from "@/lib/live-helpers";
import { CartPlusIcon } from "@/components/live/LiveIcons";

export function LiveProductCard({
  item,
  nowMs,
  disabled,
  adding,
  onQuickBuy,
  onAddCart,
}: {
  item: LiveProductItemDTO;
  nowMs: number;
  disabled: boolean;
  adding: boolean;
  onQuickBuy: (item: LiveProductItemDTO) => void;
  onAddCart: (item: LiveProductItemDTO) => void;
}) {
  const pricing = getDisplayLivePricing(item, nowMs);
  const outOfStock = item.available_qty <= 0;
  const actionDisabled = disabled || outOfStock;

  return (
    <div className="flex items-center gap-3 rounded-xl border border-slate-200/80 bg-white p-2.5 transition-colors duration-150 hover:border-slate-300">
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img
        src={item.image_url}
        alt={item.product_title}
        className="h-14 w-14 shrink-0 rounded-lg bg-[#F5F6F9] object-cover"
      />
      <div className="min-w-0 flex-1">
        <p className="truncate text-xs font-semibold text-[#172033]">{item.product_title}</p>
        <p className="truncate text-[11px] text-[#64748B]">
          {item.variant_title} ·{" "}
          <span className={outOfStock ? "font-semibold text-[#E11D48]" : "text-[#64748B]"}>
            {outOfStock ? "Hết hàng" : `Còn ${item.available_qty}`}
          </span>
        </p>
        <div className="mt-1 flex flex-wrap items-baseline gap-1.5">
          <span className="text-sm font-bold text-[#E11D48]">{formatVnd(pricing.priceVnd)}</span>
          {pricing.originalPriceVnd && (
            <span className="text-[11px] text-[#64748B] line-through">
              {formatVnd(pricing.originalPriceVnd)}
            </span>
          )}
          {pricing.discountBadge && (
            <span className="rounded bg-[#E11D48]/10 px-1 py-0.5 text-[10px] font-bold text-[#E11D48]">
              {pricing.discountBadge}
            </span>
          )}
        </div>
      </div>

      <div className="flex shrink-0 items-center gap-1.5">
        <button
          type="button"
          disabled={actionDisabled || adding}
          onClick={() => onAddCart(item)}
          aria-label={`Thêm ${item.product_title} vào giỏ`}
          title="Thêm vào giỏ"
          className="inline-flex h-8 w-8 items-center justify-center rounded-lg border border-slate-200 bg-white text-[#172033] transition-colors hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-45"
        >
          <CartPlusIcon size={15} />
        </button>
        <button
          type="button"
          disabled={actionDisabled}
          onClick={() => onQuickBuy(item)}
          className="inline-flex h-8 items-center justify-center rounded-lg bg-[#2563EB] px-2.5 text-xs font-semibold text-white transition-colors hover:bg-[#1D4ED8] disabled:cursor-not-allowed disabled:bg-slate-200 disabled:text-slate-400"
        >
          Mua
        </button>
      </div>
    </div>
  );
}
