"use client";

import { useMemo, useState } from "react";
import type { LiveProductItemDTO } from "@/lib/commerce-api";
import { LiveProductCard } from "@/components/live/LiveProductCard";
import { PinnedProduct } from "@/components/live/PinnedProduct";
import { SearchIcon, ShoppingBagIcon } from "@/components/live/LiveIcons";

export function LiveProductPanel({
  pinnedProduct,
  products,
  nowMs,
  disabled,
  addingVariantId,
  onQuickBuy,
  onAddCart,
}: {
  pinnedProduct: LiveProductItemDTO | null;
  products: LiveProductItemDTO[];
  nowMs: number;
  disabled: boolean;
  addingVariantId: string | null;
  onQuickBuy: (item: LiveProductItemDTO) => void;
  onAddCart: (item: LiveProductItemDTO) => void;
}) {
  const [query, setQuery] = useState("");

  // Avoid repeating the pinned product in the secondary list on desktop
  const otherProducts = useMemo(() => {
    const base = pinnedProduct
      ? products.filter((p) => p.id !== pinnedProduct.id)
      : products;
    const q = query.trim().toLocaleLowerCase();
    if (!q) return base;
    return base.filter(
      (p) =>
        p.product_title.toLocaleLowerCase().includes(q) ||
        p.variant_title.toLocaleLowerCase().includes(q),
    );
  }, [pinnedProduct, products, query]);

  const showSearch = products.length >= 4;

  return (
    <section
      aria-label="Danh sách sản phẩm trong phiên LIVE"
      className="flex h-full min-h-[340px] flex-col overflow-hidden rounded-xl border border-slate-200/70 bg-white shadow-[0_2px_10px_rgba(15,23,42,0.04)] lg:min-h-0"
    >
      <div className="flex items-center justify-between border-b border-slate-100 px-4 py-2.5">
        <div className="flex items-center gap-2">
          <ShoppingBagIcon size={15} className="text-[#2563EB]" />
          <h2 className="text-sm font-bold text-[#172033]">Sản phẩm phiên LIVE</h2>
        </div>
        <span className="rounded-full bg-[#F5F6F9] px-2.5 py-0.5 text-[11px] font-semibold text-[#64748B]">
          {products.length} sản phẩm
        </span>
      </div>

      <div className="fs-thin-scroll flex-1 space-y-3 overflow-y-auto p-3.5">
        {pinnedProduct && (
          <PinnedProduct
            item={pinnedProduct}
            nowMs={nowMs}
            disabled={disabled}
            adding={addingVariantId === pinnedProduct.variant_id}
            onQuickBuy={onQuickBuy}
            onAddCart={onAddCart}
          />
        )}

        {showSearch && (
          <div className="relative">
            <SearchIcon
              size={14}
              className="pointer-events-none absolute top-1/2 left-3 -translate-y-1/2 text-[#64748B]"
            />
            <input
              type="search"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Tìm sản phẩm trong phiên..."
              aria-label="Tìm sản phẩm trong phiên LIVE"
              className="h-9 w-full rounded-lg border border-slate-200 bg-[#F5F6F9] pr-3 pl-8 text-xs text-[#172033] placeholder-[#64748B] focus:border-[#2563EB] focus:bg-white focus:outline-none"
            />
          </div>
        )}

        {products.length === 0 ? (
          <div className="flex flex-col items-center justify-center py-10 text-center">
            <ShoppingBagIcon size={24} className="text-slate-300" />
            <p className="mt-2 text-xs font-semibold text-[#172033]">
              Chưa có sản phẩm nào trong phiên
            </p>
            <p className="mt-1 text-[11px] text-[#64748B]">
              Sản phẩm ưu đãi sẽ xuất hiện ngay khi cửa hàng cập nhật.
            </p>
          </div>
        ) : otherProducts.length === 0 && query.trim() ? (
          <p className="py-6 text-center text-xs text-[#64748B]">
            Không tìm thấy sản phẩm khớp với &ldquo;{query.trim()}&rdquo;.
          </p>
        ) : (
          <div className="space-y-2">
            {otherProducts.map((item) => (
              <LiveProductCard
                key={item.id}
                item={item}
                nowMs={nowMs}
                disabled={disabled}
                adding={addingVariantId === item.variant_id}
                onQuickBuy={onQuickBuy}
                onAddCart={onAddCart}
              />
            ))}
          </div>
        )}
      </div>
    </section>
  );
}
