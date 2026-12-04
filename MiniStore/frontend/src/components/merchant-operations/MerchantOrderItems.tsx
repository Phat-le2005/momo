import { type OrderDTO } from "@/lib/commerce-api";
import { ProductThumbnail } from "./ProductThumbnail";

export function MerchantOrderItems({ items, compact = false }: { items: OrderDTO["items"]; compact?: boolean }) {
  if (!items.length) return null;
  const visibleItems = compact ? items.slice(0, 1) : items;
  return <div className="space-y-1.5">
    <ul className="space-y-2" aria-label="Sản phẩm trong đơn">
      {visibleItems.map(item => <li key={item.id} className="flex min-w-0 items-center gap-3">
        <ProductThumbnail src={item.image_url_snapshot} className={compact ? "size-12" : "size-14"} />
        <div className="min-w-0">
          <p className="break-words text-sm font-semibold text-slate-900">{item.product_title_snapshot}</p>
          <p className="text-xs text-slate-600">{item.variant_title_snapshot} · SL {item.quantity}</p>
        </div>
      </li>)}
    </ul>
    {compact && items.length > 1 && <p className="text-xs text-slate-600">Và {items.length - 1} mặt hàng khác</p>}
  </div>;
}
