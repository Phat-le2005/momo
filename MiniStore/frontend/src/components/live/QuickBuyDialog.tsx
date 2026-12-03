"use client";

import { useEffect, useRef, useState } from "react";
import type { LiveProductItemDTO } from "@/lib/commerce-api";
import { formatVnd } from "@/lib/commerce-utils";
import { getDisplayLivePricing, hasQuickBuyOfferChanged } from "@/lib/live-helpers";
import { validQuantity } from "@/lib/user-workflow";
import { AlertTriangleIcon, CloseIcon, MinusIcon, PlusIcon } from "@/components/live/LiveIcons";

export function QuickBuyDialog({
  initialProduct,
  latestProduct,
  nowMs,
  sessionEnded,
  onClose,
  onProceedCheckout,
}: {
  initialProduct: LiveProductItemDTO;
  latestProduct: LiveProductItemDTO | undefined;
  nowMs: number;
  sessionEnded: boolean;
  onClose: () => void;
  onProceedCheckout: (product: LiveProductItemDTO, qty: number) => void;
}) {
  const [confirmedSnapshot, setConfirmedSnapshot] = useState<LiveProductItemDTO>(initialProduct);
  const [qty, setQty] = useState(1);
  const closeBtnRef = useRef<HTMLButtonElement>(null);

  const activeItem = latestProduct ?? confirmedSnapshot;
  const maxQty = Math.max(0, Math.min(50, activeItem.available_qty));
  const clampedQty = maxQty > 0 ? Math.min(qty, maxQty) : 0;

  const drift = hasQuickBuyOfferChanged(confirmedSnapshot, latestProduct);
  const pricing = getDisplayLivePricing(activeItem, nowMs);
  const subtotal = pricing.priceVnd * Math.max(0, clampedQty);
  const canProceed =
    !sessionEnded &&
    !drift.changed &&
    maxQty > 0 &&
    validQuantity(clampedQty, activeItem.available_qty);

  useEffect(() => {
    closeBtnRef.current?.focus();
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [onClose]);

  return (
    <div
      className="fixed inset-0 z-50 flex items-end justify-center bg-black/55 p-0 backdrop-blur-[2px] sm:items-center sm:p-4"
      role="presentation"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="quick-buy-title"
        className="w-full max-w-md rounded-t-2xl bg-white p-5 pb-[calc(1.25rem+env(safe-area-inset-bottom,0px))] text-[#172033] shadow-2xl sm:rounded-2xl sm:pb-5"
      >
        <div className="flex items-center justify-between border-b border-slate-100 pb-3">
          <h3 id="quick-buy-title" className="text-base font-bold text-[#172033]">
            Mua nhanh trong phiên LIVE
          </h3>
          <button
            ref={closeBtnRef}
            type="button"
            onClick={onClose}
            aria-label="Đóng hộp thoại mua nhanh"
            className="inline-flex h-8 w-8 items-center justify-center rounded-lg text-[#64748B] transition-colors hover:bg-slate-100 hover:text-[#172033]"
          >
            <CloseIcon size={16} />
          </button>
        </div>

        {sessionEnded && (
          <div className="mt-3 flex items-start gap-2 rounded-xl border border-amber-200 bg-amber-50 p-3 text-xs text-amber-900">
            <AlertTriangleIcon size={16} className="mt-0.5 shrink-0 text-amber-600" />
            <span>Phiên LIVE đã kết thúc. Không thể tiếp tục đặt mua nhanh theo phiên này.</span>
          </div>
        )}

        {drift.changed && !sessionEnded && (
          <div className="mt-3 space-y-2 rounded-xl border border-amber-200 bg-amber-50 p-3 text-xs text-amber-950">
            <div className="flex items-start gap-2">
              <AlertTriangleIcon size={16} className="mt-0.5 shrink-0 text-amber-600" />
              <p className="leading-relaxed">{drift.reasonVi}</p>
            </div>
            {latestProduct && (
              <button
                type="button"
                onClick={() => {
                  setConfirmedSnapshot(latestProduct);
                  setQty((q) => Math.min(Math.max(1, latestProduct.available_qty), Math.max(1, q)));
                }}
                className="rounded-lg bg-amber-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-amber-700"
              >
                Xác nhận giá &amp; tồn kho mới
              </button>
            )}
          </div>
        )}

        <div className="mt-4 flex items-start gap-3">
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img
            src={activeItem.image_url}
            alt={activeItem.product_title}
            className="h-20 w-20 shrink-0 rounded-xl border border-slate-200 bg-[#F5F6F9] object-cover"
          />
          <div className="min-w-0 flex-1">
            <p className="line-clamp-2 text-sm font-bold text-[#172033]">
              {activeItem.product_title}
            </p>
            <p className="mt-0.5 text-xs text-[#64748B]">{activeItem.variant_title}</p>
            <div className="mt-1.5 flex flex-wrap items-baseline gap-2">
              <span className="text-lg font-bold text-[#E11D48]">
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
          </div>
        </div>

        <div className="mt-4 flex items-center justify-between rounded-xl bg-[#F5F6F9] px-3.5 py-3">
          <div>
            <p className="text-xs font-semibold text-[#172033]">Số lượng</p>
            <p className={`text-[11px] ${maxQty <= 0 ? "font-semibold text-[#E11D48]" : "text-[#64748B]"}`}>
              {maxQty <= 0 ? "Đã hết hàng" : `Tồn kho khả dụng: ${activeItem.available_qty}`}
            </p>
          </div>
          <div className="inline-flex items-center rounded-lg border border-slate-300 bg-white">
            <button
              type="button"
              disabled={clampedQty <= 1}
              onClick={() => setQty((q) => Math.max(1, q - 1))}
              aria-label="Giảm số lượng"
              className="inline-flex h-9 w-9 items-center justify-center text-[#172033] hover:bg-slate-50 disabled:opacity-40"
            >
              <MinusIcon size={14} />
            </button>
            <span className="min-w-9 text-center text-sm font-bold text-[#172033]">
              {clampedQty}
            </span>
            <button
              type="button"
              disabled={clampedQty >= maxQty}
              onClick={() => setQty((q) => Math.min(maxQty, q + 1))}
              aria-label="Tăng số lượng"
              className="inline-flex h-9 w-9 items-center justify-center text-[#172033] hover:bg-slate-50 disabled:opacity-40"
            >
              <PlusIcon size={14} />
            </button>
          </div>
        </div>

        <div className="mt-4 flex items-center justify-between border-t border-slate-100 pt-3">
          <span className="text-xs font-medium text-[#64748B]">Tạm tính</span>
          <span className="text-lg font-bold text-[#172033]">{formatVnd(subtotal)}</span>
        </div>

        <p className="mt-1.5 text-[11px] text-[#64748B]">
          Giá giao dịch cuối cùng và tồn kho sẽ được xác thực lại tại bước thanh toán.
        </p>

        <button
          type="button"
          disabled={!canProceed}
          onClick={() => onProceedCheckout(activeItem, clampedQty)}
          className="mt-4 inline-flex h-11 w-full items-center justify-center rounded-xl bg-[#2563EB] px-4 text-sm font-semibold text-white transition-colors duration-150 hover:bg-[#1D4ED8] disabled:cursor-not-allowed disabled:bg-slate-200 disabled:text-slate-400"
        >
          Tiếp tục thanh toán
        </button>
      </div>
    </div>
  );
}
