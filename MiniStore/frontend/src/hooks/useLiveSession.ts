"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import {
  type CartDTO,
  type CustomerIdentityDTO,
  type LiveProductItemDTO,
  type LiveSessionDTO,
  commerceFetch,
  ensureCustomerBootstrap,
  getStoredCustomerToken,
  mutationOutcomeUnknown,
} from "@/lib/commerce-api";
import { liveSessionFingerprint } from "@/lib/live-helpers";
import { useLivePolling } from "@/hooks/useLivePolling";

export type LiveToastTone = "success" | "warning" | "error";

export type LiveToastMessage = {
  id: number;
  tone: LiveToastTone;
  text: string;
};

export function useLiveSession() {
  const [live, setLive] = useState<LiveSessionDTO | null>(null);
  const [customer, setCustomer] = useState<CustomerIdentityDTO | null>(null);
  const [cart, setCart] = useState<CartDTO | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [addingVariantId, setAddingVariantId] = useState<string | null>(null);
  const [sendingComment, setSendingComment] = useState(false);
  const [toast, setToast] = useState<LiveToastMessage | null>(null);

  const addLock = useRef(false);
  const commentLock = useRef(false);
  const lastLiveFingerprint = useRef<string>("");
  const lastCartFingerprint = useRef<string>("");
  const toastSeq = useRef(0);

  const pushToast = useCallback((tone: LiveToastTone, text: string) => {
    toastSeq.current += 1;
    setToast({ id: toastSeq.current, tone, text });
  }, []);

  const dismissToast = useCallback(() => setToast(null), []);

  useEffect(() => {
    if (!toast) return;
    const t = setTimeout(() => setToast((cur) => (cur?.id === toast.id ? null : cur)), 4500);
    return () => clearTimeout(t);
  }, [toast]);

  const fetchSnapshot = useCallback(async (customerToken: string, signal?: AbortSignal) => {
    const [liveData, cartData] = await Promise.all([
      commerceFetch<LiveSessionDTO>("/api/v1/store/live", { customerToken, signal }),
      commerceFetch<CartDTO>("/api/v1/store/cart", { customerToken, signal }),
    ]);
    if (getStoredCustomerToken() !== customerToken) return;

    const liveFp = liveSessionFingerprint(liveData);
    if (liveFp !== lastLiveFingerprint.current) {
      lastLiveFingerprint.current = liveFp;
      setLive(liveData);
    }

    const cartFp = `${cartData.cart_id}|${cartData.total_vnd}|${cartData.items.map((i) => `${i.variant_id}:${i.quantity}`).join(",")}`;
    if (cartFp !== lastCartFingerprint.current) {
      lastCartFingerprint.current = cartFp;
      setCart(cartData);
    }
    setLoadError(null);
  }, []);

  const reload = useCallback(async () => {
    setLoading(true);
    setLoadError(null);
    try {
      const { activeCustomer } = await ensureCustomerBootstrap();
      setCustomer(activeCustomer);
      await fetchSnapshot(activeCustomer.session_token);
    } catch (err) {
      setLoadError(err instanceof Error ? err.message : "Không thể tải phiên LIVE. Vui lòng thử lại.");
    } finally {
      setLoading(false);
    }
  }, [fetchSnapshot]);

  useEffect(() => {
    let mounted = true;
    const controller = new AbortController();
    async function init() {
      try {
        const { activeCustomer } = await ensureCustomerBootstrap();
        if (!mounted) return;
        setCustomer(activeCustomer);
        await fetchSnapshot(activeCustomer.session_token, controller.signal);
      } catch (err) {
        if (!mounted || controller.signal.aborted) return;
        setLoadError(err instanceof Error ? err.message : "Không thể tải phiên LIVE.");
      } finally {
        if (mounted) setLoading(false);
      }
    }
    void init();
    return () => {
      mounted = false;
      controller.abort();
    };
  }, [fetchSnapshot]);

  const { connectionState } = useLivePolling({
    enabled: Boolean(customer?.session_token) && !loading,
    intervalMs: 4000,
    onPoll: async (signal) => {
      const token = customer?.session_token;
      if (!token || getStoredCustomerToken() !== token) return;
      await fetchSnapshot(token, signal);
    },
  });

  const addToCart = useCallback(
    async (item: LiveProductItemDTO) => {
      const customerToken = customer?.session_token;
      if (
        !live ||
        !customerToken ||
        getStoredCustomerToken() !== customerToken ||
        addLock.current ||
        item.available_qty <= 0
      ) {
        return;
      }
      addLock.current = true;
      setAddingVariantId(item.variant_id);
      try {
        const updated = await commerceFetch<CartDTO>("/api/v1/store/cart/items", {
          method: "POST",
          customerToken,
          body: JSON.stringify({
            variant_id: item.variant_id,
            quantity: 1,
            live_session_id: live.id,
          }),
        });
        if (getStoredCustomerToken() !== customerToken) return;
        setCart(updated);
        lastCartFingerprint.current = `${updated.cart_id}|${updated.total_vnd}|${updated.items.map((i) => `${i.variant_id}:${i.quantity}`).join(",")}`;
        pushToast("success", `Đã thêm "${item.product_title}" vào giỏ hàng.`);
      } catch (err) {
        if (getStoredCustomerToken() !== customerToken) return;
        if (mutationOutcomeUnknown(err)) {
          pushToast("warning", "Chưa xác định kết quả thêm giỏ. Đang đồng bộ lại dữ liệu phiên.");
          try {
            await fetchSnapshot(customerToken);
          } catch {
            setCart(null);
          }
        } else {
          pushToast("error", err instanceof Error ? err.message : "Không thể thêm sản phẩm vào giỏ.");
        }
      } finally {
        addLock.current = false;
        setAddingVariantId(null);
      }
    },
    [customer?.session_token, fetchSnapshot, live, pushToast],
  );

  const sendComment = useCallback(
    async (message: string): Promise<boolean> => {
      const customerToken = customer?.session_token;
      const trimmed = message.trim();
      if (
        !live ||
        !customerToken ||
        getStoredCustomerToken() !== customerToken ||
        !trimmed ||
        commentLock.current
      ) {
        return false;
      }
      commentLock.current = true;
      setSendingComment(true);
      let saved = false;
      try {
        await commerceFetch("/api/v1/store/live/" + encodeURIComponent(live.id) + "/comments", {
          method: "POST",
          customerToken,
          body: JSON.stringify({ message: trimmed }),
        });
        saved = true;
        if (getStoredCustomerToken() !== customerToken) return true;
        await fetchSnapshot(customerToken);
        return true;
      } catch (err) {
        if (getStoredCustomerToken() !== customerToken) return saved;
        if (saved) {
          pushToast("warning", "Bình luận đã gửi nhưng chưa đồng bộ lại được danh sách.");
        } else if (mutationOutcomeUnknown(err)) {
          pushToast("warning", "Chưa xác định kết quả gửi bình luận. Vui lòng kiểm tra trước khi gửi lại.");
        } else {
          pushToast("error", err instanceof Error ? err.message : "Không thể gửi bình luận.");
        }
        return saved;
      } finally {
        commentLock.current = false;
        setSendingComment(false);
      }
    },
    [customer?.session_token, fetchSnapshot, live, pushToast],
  );

  const cartCount = cart ? cart.items.reduce((sum, item) => sum + item.quantity, 0) : 0;

  return {
    live,
    customer,
    cart,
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
  };
}
