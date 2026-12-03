"use client";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import type { LiveProductItemDTO } from "@/lib/commerce-api";
import { isLiveSessionEnded } from "@/lib/live-helpers";
import { validQuantity } from "@/lib/user-workflow";
import { useLiveSession } from "@/hooks/useLiveSession";
import { StoreShell } from "@/components/StoreShell";
import { LiveChat } from "@/components/live/LiveChat";
import { LiveHeader } from "@/components/live/LiveHeader";
import { CloseIcon, MessageSquareIcon, RefreshIcon, ShoppingBagIcon } from "@/components/live/LiveIcons";
import { LiveProductPanel } from "@/components/live/LiveProductPanel";
import { LiveConnectionBanner, LiveEndedBanner, LiveToast } from "@/components/live/LiveStatus";
import { LiveVideoPlayer } from "@/components/live/LiveVideoPlayer";
import { PinnedProduct } from "@/components/live/PinnedProduct";
import { QuickBuyDialog } from "@/components/live/QuickBuyDialog";

function LiveSkeleton() {
  return (
    <div className="space-y-3" aria-busy="true" aria-label="Đang tải phiên LIVE">
      <div className="h-16 animate-pulse rounded-xl bg-white" />
      <div className="grid grid-cols-1 gap-3 lg:h-[620px] lg:grid-cols-[minmax(0,50fr)_minmax(240px,22fr)_minmax(290px,28fr)]">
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

  useEffect(() => {
    const t = setInterval(() => setNowMs(Date.now()), 1000);
    return () => clearInterval(t);
  }, []);

  const sessionEnded = isLiveSessionEnded(live, nowMs);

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
    ? live?.products.find((p) => p.variant_id === quickBuyInitial.variant_id) ??
      (live?.pinned_product?.variant_id === quickBuyInitial.variant_id ? live.pinned_product : undefined)
    : undefined;

  return (
    <StoreShell cartCount={cartCount} customerName={customer?.display_name} wide>
      <div className="fs-live-shell space-y-3">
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
            <LiveHeader live={live} isEnded={sessionEnded} />

            <LiveConnectionBanner state={connectionState} onRetry={() => void reload()} />
            {sessionEnded && <LiveEndedBanner />}

            {/* Desktop 3-column workspace (50% Stage / 22% Chat / 28% Products) */}
            <div className="hidden lg:grid lg:h-[calc(100dvh-175px)] lg:min-h-[540px] lg:max-h-[820px] lg:grid-cols-[minmax(0,50fr)_minmax(240px,22fr)_minmax(290px,28fr)] lg:gap-3">
              <div className="min-h-0 min-w-0">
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

              <div className="min-h-0 min-w-0">
                <LiveChat
                  comments={live?.recent_comments ?? []}
                  sending={sendingComment}
                  disabled={sessionEnded || !live}
                  onSend={sendComment}
                />
              </div>

              <div className="min-h-0 min-w-0">
                <LiveProductPanel
                  pinnedProduct={live?.pinned_product ?? null}
                  products={live?.products ?? []}
                  nowMs={nowMs}
                  disabled={sessionEnded || !live}
                  addingVariantId={addingVariantId}
                  onQuickBuy={handleOpenQuickBuy}
                  onAddCart={(item) => void addToCart(item)}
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

              {/* Compact pinned product right below stage on mobile/tablet */}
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

              {/* Mobile quick bar to open product bottom sheet or switch tab */}
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => setMobileSheetOpen(true)}
                  className="inline-flex h-10 items-center gap-1.5 rounded-xl bg-[#2563EB] px-3.5 text-xs font-semibold text-white md:hidden"
                >
                  <ShoppingBagIcon size={15} />
                  <span>Giỏ LIVE ({live?.products.length ?? 0})</span>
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
                    <span>Bình luận ({live?.recent_comments.length ?? 0})</span>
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
                    <span>Sản phẩm ({live?.products.length ?? 0})</span>
                  </button>
                </div>
              </div>

              <div className="h-[380px]">
                {mobileTab === "chat" ? (
                  <LiveChat
                    comments={live?.recent_comments ?? []}
                    sending={sendingComment}
                    disabled={sessionEnded || !live}
                    onSend={sendComment}
                  />
                ) : (
                  <LiveProductPanel
                    pinnedProduct={live?.pinned_product ?? null}
                    products={live?.products ?? []}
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
                Sản phẩm phiên LIVE ({live.products.length})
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
                products={live.products}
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
