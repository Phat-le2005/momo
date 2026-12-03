"use client";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useState } from "react";
import type { LiveProductItemDTO } from "@/lib/commerce-api";
import { formatVnd } from "@/lib/commerce-utils";
import { getDisplayLivePricing, isLiveSessionEnded } from "@/lib/live-helpers";
import { validQuantity } from "@/lib/user-workflow";
import { useLiveSession } from "@/hooks/useLiveSession";
import { StoreShell } from "@/components/StoreShell";
import { LiveChat, type LiveChatItem } from "@/components/live/LiveChat";
import { LiveHeader } from "@/components/live/LiveHeader";
import { CloseIcon, MessageSquareIcon, RefreshIcon, ShoppingBagIcon } from "@/components/live/LiveIcons";
import { LiveProductPanel } from "@/components/live/LiveProductPanel";
import { LiveConnectionBanner, LiveEndedBanner, LiveToast } from "@/components/live/LiveStatus";
import { LiveVideoPlayer } from "@/components/live/LiveVideoPlayer";
import { PinnedProduct } from "@/components/live/PinnedProduct";
import { QuickBuyDialog } from "@/components/live/QuickBuyDialog";

const SIMULATED_VIEWERS = [
  "Minh Anh",
  "Hoàng Nam",
  "Thảo Nhi",
  "Quốc Bảo",
  "Lan Phương",
  "Đức Huy",
  "Khánh Linh",
  "Tuấn Kiệt",
];

function buildSimulatedPrompt(index: number, products: LiveProductItemDTO[]): { author: string; message: string } {
  const author = SIMULATED_VIEWERS[index % SIMULATED_VIEWERS.length];
  const product = products.length > 0 ? products[index % products.length] : null;
  const templates = product
    ? [
        `Shop ơi ${product.product_title} (${product.variant_title}) còn hàng không ạ?`,
        `Giá Flash Sale ${formatVnd(product.effective_price_vnd)} cho ${product.product_title} hời quá!`,
        `Mình muốn xem kỹ hơn mẫu ${product.product_title} trong giỏ LIVE nhé shop.`,
        `${product.product_title} có giao nhanh nội thành không shop ơi?`,
        `Còn ${product.available_qty} suất cho ${product.product_title} kìa mọi người!`,
        `Shop ghim lại ${product.product_title} giúp mình đặt thử với ạ.`,
      ]
    : [
        "Phiên LIVE hôm nay nhiều ưu đãi quá shop ơi!",
        "Shop tư vấn giúp mình sản phẩm đang ghim nhé.",
        "Giá ưu đãi giờ vàng áp dụng trực tiếp khi bấm Mua ngay đúng không shop?",
      ];
  return {
    author,
    message: templates[index % templates.length],
  };
}

function LiveSkeleton() {
  return (
    <div className="flex flex-1 flex-col gap-3" aria-busy="true" aria-label="Đang tải phiên LIVE">
      <div className="h-16 shrink-0 animate-pulse rounded-xl bg-white" />
      <div className="grid flex-1 grid-cols-1 gap-3 lg:min-h-0 lg:grid-cols-[minmax(0,50fr)_minmax(240px,22fr)_minmax(290px,28fr)]">
        <div className="h-[380px] animate-pulse rounded-xl bg-slate-800/80 lg:h-full" />
        <div className="h-[320px] animate-pulse rounded-xl bg-white lg:h-full" />
        <div className="h-[340px] animate-pulse rounded-xl bg-white lg:h-full" />
      </div>
    </div>
  );
}

export function LiveRoom() {
  const router = useRouter();
  const {
    live,
    customer,
    cartCount,
    loading,
    loadError,
    connectionState,
    addingVariantId,
    sendingComment,
    toast,
    dismissToast,
    reload,
    addToCart,
    sendComment,
  } = useLiveSession();

  const [nowMs, setNowMs] = useState(() => Date.now());
  const [quickBuyInitial, setQuickBuyInitial] = useState<LiveProductItemDTO | null>(null);
  const [mobileTab, setMobileTab] = useState<"products" | "chat">("chat");
  const [mobileSheetOpen, setMobileSheetOpen] = useState(false);

  // Looping visual simulation (comments + product spotlight) — never creates fake orders
  const [simComments, setSimComments] = useState<LiveChatItem[]>([]);
  const [spotlightIndex, setSpotlightIndex] = useState(0);

  useEffect(() => {
    const t = setInterval(() => setNowMs(Date.now()), 1000);
    return () => clearInterval(t);
  }, []);

  const sessionEnded = isLiveSessionEnded(live, nowMs);
  const liveProducts = useMemo(() => live?.products ?? [], [live?.products]);

  // Looping simulated chat messages every 4.5s (visual ambiance only; real purchases stay user-driven)
  useEffect(() => {
    if (!live || sessionEnded || liveProducts.length === 0) return;
    let tick = 0;

    const appendSimulated = () => {
      if (typeof document !== "undefined" && document.visibilityState === "hidden") return;
      const entry = buildSimulatedPrompt(tick, liveProducts);
      const id = `sim-${tick}-${Date.now()}`;
      tick += 1;
      setSimComments((prev) => [
        ...prev.slice(-19),
        {
          id,
          author_name: entry.author,
          message: entry.message,
          created_at: new Date().toISOString(),
          isSimulated: true,
        },
      ]);
    };

    const initialTimer = setTimeout(appendSimulated, 1500);
    const interval = setInterval(appendSimulated, 4500);
    return () => {
      clearTimeout(initialTimer);
      clearInterval(interval);
    };
  }, [live, liveProducts, sessionEnded]);

  // Looping product spotlight card on stage every 7s cycling through real backend products
  useEffect(() => {
    if (!live || sessionEnded || liveProducts.length <= 1) return;
    const interval = setInterval(() => {
      if (typeof document !== "undefined" && document.visibilityState === "hidden") return;
      setSpotlightIndex((i) => (i + 1) % liveProducts.length);
    }, 7000);
    return () => clearInterval(interval);
  }, [live, liveProducts.length, sessionEnded]);

  const combinedComments = useMemo<LiveChatItem[]>(() => {
    const persisted: LiveChatItem[] = (live?.recent_comments ?? []).map((c) => ({
      ...c,
      isSimulated: false,
    }));
    return [...simComments, ...persisted].sort(
      (a, b) => Date.parse(a.created_at) - Date.parse(b.created_at),
    );
  }, [live?.recent_comments, simComments]);

  const spotlightProduct =
    liveProducts.length > 0
      ? liveProducts[spotlightIndex % liveProducts.length]
      : live?.pinned_product ?? null;

  const spotlightPricing = spotlightProduct
    ? getDisplayLivePricing(spotlightProduct, nowMs)
    : null;

  const handleOpenQuickBuy = useCallback((item: LiveProductItemDTO) => {
    setMobileSheetOpen(false);
    setQuickBuyInitial(item);
  }, []);

  const handleProceedCheckout = useCallback(
    (product: LiveProductItemDTO, qty: number) => {
      if (!live || !customer || sessionEnded || !validQuantity(qty, product.available_qty)) return;
      const params = new URLSearchParams({
        variant_id: product.variant_id,
        qty: String(qty),
        live_session_id: live.id,
      });
      setQuickBuyInitial(null);
      router.push("/checkout?" + params.toString());
    },
    [customer, live, router, sessionEnded],
  );

  const latestQuickBuyProduct = quickBuyInitial
    ? liveProducts.find((p) => p.variant_id === quickBuyInitial.variant_id) ??
      (live?.pinned_product?.variant_id === quickBuyInitial.variant_id ? live.pinned_product : undefined)
    : undefined;

  return (
    <StoreShell cartCount={cartCount} customerName={customer?.display_name} wide>
      <div className="fs-live-shell flex flex-1 flex-col gap-2.5 lg:min-h-0">
        {loading && !live ? (
          <LiveSkeleton />
        ) : loadError && !live ? (
          <div className="flex flex-col items-center justify-center rounded-xl border border-slate-200 bg-white px-6 py-14 text-center">
            <p className="text-base font-bold text-[#172033]">Không thể tải phiên LIVE</p>
            <p className="mt-1.5 max-w-md text-xs text-[#64748B]">{loadError}</p>
            <button
              type="button"
              onClick={() => void reload()}
              className="mt-4 inline-flex items-center gap-1.5 rounded-lg bg-[#2563EB] px-4 py-2 text-xs font-semibold text-white hover:bg-[#1D4ED8]"
            >
              <RefreshIcon size={14} />
              Tải lại phiên LIVE
            </button>
          </div>
        ) : (
          <>
            <div className="shrink-0 space-y-2">
              <LiveHeader live={live} isEnded={sessionEnded} />
              <LiveConnectionBanner state={connectionState} onRetry={() => void reload()} />
              {sessionEnded && <LiveEndedBanner />}
            </div>

            {/* Desktop 3-column workspace: Full-bleed 9:16 Video Stage | Spacious Products | Live Chat */}
            <div className="hidden lg:grid lg:min-h-0 lg:flex-1 lg:grid-cols-[minmax(320px,375px)_minmax(0,1fr)_minmax(300px,345px)] lg:gap-3.5">
              <div className="relative min-h-0 min-w-0 overflow-hidden rounded-xl shadow-[0_4px_20px_rgba(15,23,42,0.14)]">
                <LiveVideoPlayer
                  sessionTitle={live?.title || "FinShop LIVE"}
                  merchantName={live?.merchant_name || "FinShop Official"}
                  hostName={live?.host_name || ""}
                  participantsCount={live?.active_participants_count}
                  isEnded={sessionEnded}
                  fallbackImageUrl={live?.pinned_product?.image_url}
                  fallbackProductTitle={live?.pinned_product?.product_title}
                />

                {/* Sleek Glassmorphic Spotlight Card flush at bottom of 9:16 video */}
                {spotlightProduct && spotlightPricing && !sessionEnded && (
                  <div className="pointer-events-auto absolute inset-x-3 bottom-3 z-20 flex items-center gap-2.5 rounded-xl border border-white/20 bg-white/95 p-2 text-[#172033] shadow-lg backdrop-blur-md transition-all duration-200">
                    {/* eslint-disable-next-line @next/next/no-img-element */}
                    <img
                      src={spotlightProduct.image_url}
                      alt={spotlightProduct.product_title}
                      className="h-11 w-11 shrink-0 rounded-lg bg-[#F5F6F9] object-cover"
                    />
                    <div className="min-w-0 flex-1">
                      <span className="inline-block rounded bg-[#2563EB]/10 px-1.5 py-0.5 text-[10px] font-semibold text-[#2563EB]">
                        Đang giới thiệu · Còn {spotlightProduct.available_qty}
                      </span>
                      <p className="mt-0.5 truncate text-xs font-bold text-[#172033]">
                        {spotlightProduct.product_title}
                      </p>
                      <div className="flex items-baseline gap-1.5">
                        <span className="text-xs font-bold text-[#E11D48]">
                          {formatVnd(spotlightPricing.priceVnd)}
                        </span>
                        {spotlightPricing.originalPriceVnd && (
                          <span className="text-[10px] text-[#64748B] line-through">
                            {formatVnd(spotlightPricing.originalPriceVnd)}
                          </span>
                        )}
                      </div>
                    </div>
                    <button
                      type="button"
                      disabled={spotlightProduct.available_qty <= 0}
                      onClick={() => handleOpenQuickBuy(spotlightProduct)}
                      className="shrink-0 rounded-lg bg-[#2563EB] px-2.5 py-1.5 text-[11px] font-semibold text-white transition-colors hover:bg-[#1D4ED8] disabled:bg-slate-200 disabled:text-slate-400"
                    >
                      Mua ngay
                    </button>
                  </div>
                )}
              </div>

              <div className="min-h-0 min-w-0">
                <LiveProductPanel
                  pinnedProduct={live?.pinned_product ?? null}
                  products={liveProducts}
                  nowMs={nowMs}
                  disabled={sessionEnded || !live}
                  addingVariantId={addingVariantId}
                  onQuickBuy={handleOpenQuickBuy}
                  onAddCart={(item) => void addToCart(item)}
                />
              </div>

              <div className="min-h-0 min-w-0">
                <LiveChat
                  comments={combinedComments}
                  sending={sendingComment}
                  disabled={sessionEnded || !live}
                  onSend={sendComment}
                />
              </div>
            </div>

            {/* Tablet & Mobile responsive workspace */}
            <div className="space-y-3 lg:hidden">
              <div className="aspect-[9/13] max-h-[58dvh] w-full md:aspect-video md:max-h-[460px]">
                <LiveVideoPlayer
                  sessionTitle={live?.title || "FinShop LIVE"}
                  merchantName={live?.merchant_name || "FinShop Official"}
                  hostName={live?.host_name || ""}
                  participantsCount={live?.active_participants_count}
                  isEnded={sessionEnded}
                  fallbackImageUrl={live?.pinned_product?.image_url}
                  fallbackProductTitle={live?.pinned_product?.product_title}
                />
              </div>

              {live?.pinned_product && (
                <PinnedProduct
                  item={live.pinned_product}
                  nowMs={nowMs}
                  disabled={sessionEnded}
                  adding={addingVariantId === live.pinned_product.variant_id}
                  onQuickBuy={handleOpenQuickBuy}
                  onAddCart={(item) => void addToCart(item)}
                  compact
                />
              )}

              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => setMobileSheetOpen(true)}
                  className="inline-flex h-10 items-center gap-1.5 rounded-xl bg-[#2563EB] px-3.5 text-xs font-semibold text-white md:hidden"
                >
                  <ShoppingBagIcon size={15} />
                  <span>Giỏ LIVE ({liveProducts.length})</span>
                </button>
                <div
                  role="tablist"
                  aria-label="Chuyển giữa bình luận và danh sách sản phẩm"
                  className="grid flex-1 grid-cols-2 rounded-xl border border-slate-200 bg-white p-1"
                >
                  <button
                    type="button"
                    role="tab"
                    aria-selected={mobileTab === "chat"}
                    onClick={() => setMobileTab("chat")}
                    className={`inline-flex h-8 items-center justify-center gap-1.5 rounded-lg text-xs font-semibold transition-colors ${
                      mobileTab === "chat"
                        ? "bg-[#2563EB] text-white"
                        : "text-[#64748B] hover:text-[#172033]"
                    }`}
                  >
                    <MessageSquareIcon size={14} />
                    <span>Bình luận ({combinedComments.length})</span>
                  </button>
                  <button
                    type="button"
                    role="tab"
                    aria-selected={mobileTab === "products"}
                    onClick={() => setMobileTab("products")}
                    className={`inline-flex h-8 items-center justify-center gap-1.5 rounded-lg text-xs font-semibold transition-colors ${
                      mobileTab === "products"
                        ? "bg-[#2563EB] text-white"
                        : "text-[#64748B] hover:text-[#172033]"
                    }`}
                  >
                    <ShoppingBagIcon size={14} />
                    <span>Sản phẩm ({liveProducts.length})</span>
                  </button>
                </div>
              </div>

              <div className="h-[380px]">
                {mobileTab === "chat" ? (
                  <LiveChat
                    comments={combinedComments}
                    sending={sendingComment}
                    disabled={sessionEnded || !live}
                    onSend={sendComment}
                  />
                ) : (
                  <LiveProductPanel
                    pinnedProduct={live?.pinned_product ?? null}
                    products={liveProducts}
                    nowMs={nowMs}
                    disabled={sessionEnded || !live}
                    addingVariantId={addingVariantId}
                    onQuickBuy={handleOpenQuickBuy}
                    onAddCart={(item) => void addToCart(item)}
                  />
                )}
              </div>
            </div>
          </>
        )}
      </div>

      {/* Mobile Bottom Sheet for full Live Product List */}
      {mobileSheetOpen && live && (
        <div
          className="fixed inset-0 z-40 flex items-end bg-black/55 backdrop-blur-[2px] md:hidden"
          role="presentation"
          onClick={(e) => {
            if (e.target === e.currentTarget) setMobileSheetOpen(false);
          }}
        >
          <div
            role="dialog"
            aria-modal="true"
            aria-label="Danh sách sản phẩm trong phiên LIVE"
            className="flex max-h-[82dvh] w-full flex-col overflow-hidden rounded-t-2xl bg-white pb-[env(safe-area-inset-bottom,0px)] shadow-2xl"
          >
            <div className="flex items-center justify-between border-b border-slate-100 px-4 py-3">
              <h2 className="text-sm font-bold text-[#172033]">
                Sản phẩm phiên LIVE ({liveProducts.length})
              </h2>
              <button
                type="button"
                onClick={() => setMobileSheetOpen(false)}
                aria-label="Đóng danh sách sản phẩm"
                className="inline-flex h-8 w-8 items-center justify-center rounded-lg text-[#64748B] hover:bg-slate-100"
              >
                <CloseIcon size={16} />
              </button>
            </div>
            <div className="flex-1 overflow-y-auto p-3">
              <LiveProductPanel
                pinnedProduct={live.pinned_product}
                products={liveProducts}
                nowMs={nowMs}
                disabled={sessionEnded}
                addingVariantId={addingVariantId}
                onQuickBuy={handleOpenQuickBuy}
                onAddCart={(item) => void addToCart(item)}
              />
            </div>
          </div>
        </div>
      )}

      {/* Quick Buy Dialog (Desktop Modal / Mobile Bottom Sheet) */}
      {quickBuyInitial && (
        <QuickBuyDialog
          key={quickBuyInitial.variant_id}
          initialProduct={quickBuyInitial}
          latestProduct={latestQuickBuyProduct}
          nowMs={nowMs}
          sessionEnded={sessionEnded}
          onClose={() => setQuickBuyInitial(null)}
          onProceedCheckout={handleProceedCheckout}
        />
      )}

      <LiveToast toast={toast} onDismiss={dismissToast} />
    </StoreShell>
  );
}
