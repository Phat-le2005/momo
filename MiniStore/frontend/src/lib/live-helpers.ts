import type { LiveProductItemDTO, LiveSessionDTO } from "./commerce-api";

export const DEFAULT_LIVE_VIDEO_URL = "/videos/finshop-live.mp4";
export const DEFAULT_LIVE_POSTER_URL = "/videos/finshop-live-poster.webp";

export function resolveLiveVideoUrl(envUrl: string | undefined = process.env.NEXT_PUBLIC_LIVE_VIDEO_URL): string {
  const trimmed = envUrl?.trim();
  return trimmed ? trimmed : DEFAULT_LIVE_VIDEO_URL;
}

export function isLiveSessionEnded(
  session: Pick<LiveSessionDTO, "status" | "ends_at"> | null | undefined,
  nowMs: number,
): boolean {
  if (!session) return false;
  const st = session.status.toUpperCase();
  if (st === "ENDED" || st === "CLOSED" || st === "CANCELLED" || st === "STOPPED") return true;
  if (session.ends_at) {
    const endTs = Date.parse(session.ends_at);
    if (Number.isFinite(endTs) && endTs <= nowMs) return true;
  }
  return false;
}

export function isFlashSaleActive(
  item: Pick<LiveProductItemDTO, "original_price_vnd" | "effective_price_vnd" | "flash_sale_price_vnd" | "flash_sale_ends_at">,
  nowMs: number,
): boolean {
  const hasPromoPrice =
    (item.flash_sale_price_vnd !== null && item.flash_sale_price_vnd < item.original_price_vnd) ||
    item.effective_price_vnd < item.original_price_vnd;
  if (!hasPromoPrice) return false;
  if (!item.flash_sale_ends_at) return true;
  const endTs = Date.parse(item.flash_sale_ends_at);
  return Number.isFinite(endTs) && endTs > nowMs;
}

export function getDisplayLivePricing(
  item: Pick<LiveProductItemDTO, "original_price_vnd" | "effective_price_vnd" | "flash_sale_price_vnd" | "flash_sale_ends_at">,
  nowMs: number,
) {
  const flashActive = isFlashSaleActive(item, nowMs);
  const priceVnd = flashActive ? item.effective_price_vnd : item.original_price_vnd;
  const originalPriceVnd = flashActive && item.original_price_vnd > priceVnd ? item.original_price_vnd : null;
  const pct =
    originalPriceVnd && originalPriceVnd > 0 && priceVnd < originalPriceVnd
      ? Math.round(((originalPriceVnd - priceVnd) / originalPriceVnd) * 100)
      : 0;
  const discountBadge = pct > 0 ? `-${pct}%` : null;
  return {
    flashActive,
    priceVnd,
    originalPriceVnd,
    discountBadge,
  };
}

export function hasQuickBuyOfferChanged(
  snapshot: Pick<LiveProductItemDTO, "variant_id" | "effective_price_vnd" | "available_qty" | "flash_sale_ends_at">,
  latest: Pick<LiveProductItemDTO, "variant_id" | "effective_price_vnd" | "available_qty" | "flash_sale_ends_at"> | undefined,
): { changed: boolean; reasonVi: string | null } {
  if (!latest) {
    return { changed: true, reasonVi: "Sản phẩm không còn trong phiên LIVE hiện tại." };
  }
  if (latest.effective_price_vnd !== snapshot.effective_price_vnd) {
    return { changed: true, reasonVi: "Giá ưu đãi vừa được cập nhật theo phiên hiện tại. Vui lòng xác nhận lại trước khi thanh toán." };
  }
  if (latest.available_qty !== snapshot.available_qty) {
    return { changed: true, reasonVi: `Tồn kho khả dụng vừa thay đổi (còn ${latest.available_qty}). Vui lòng kiểm tra lại số lượng.` };
  }
  if (latest.flash_sale_ends_at !== snapshot.flash_sale_ends_at) {
    return { changed: true, reasonVi: "Thời hạn Flash Sale của sản phẩm vừa thay đổi. Vui lòng xác nhận lại." };
  }
  return { changed: false, reasonVi: null };
}

export function nextPollDelayMs(consecutiveErrors: number, isHidden: boolean, baseMs = 4000): number {
  if (consecutiveErrors > 0) {
    const exp = Math.min(30000, baseMs * 2 ** Math.min(consecutiveErrors, 3));
    return isHidden ? Math.max(exp, 20000) : exp;
  }
  return isHidden ? 15000 : baseMs;
}

export function liveSessionFingerprint(live: LiveSessionDTO): string {
  const prodKey = live.products
    .map((p) => `${p.id}:${p.effective_price_vnd}:${p.available_qty}:${p.is_pinned ? 1 : 0}:${p.flash_sale_ends_at ?? ""}`)
    .join("|");
  const commentKey = live.recent_comments.map((c) => c.id).join(",");
  return `${live.id}|${live.status}|${live.active_participants_count}|${live.session_orders_count}|${live.pinned_product?.id ?? ""}|${prodKey}|${commentKey}`;
}

export function formatCommentTimeVi(iso: string): string {
  const ts = Date.parse(iso);
  if (!Number.isFinite(ts)) return "";
  return new Date(ts).toLocaleTimeString("vi-VN", { hour: "2-digit", minute: "2-digit" });
}
