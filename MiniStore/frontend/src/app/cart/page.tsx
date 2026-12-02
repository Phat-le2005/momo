"use client";

import Link from "next/link";
import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { StoreShell } from "@/components/StoreShell";
import {
  type CartDTO,
  type VoucherDTO,
  commerceFetch,
  ensureCustomerBootstrap,
  getStoredCustomerToken,
  mutationOutcomeUnknown,
  subscribeCustomerSession,
} from "@/lib/commerce-api";
import { formatVnd } from "@/lib/commerce-utils";
import { validQuantity } from "@/lib/user-workflow";

export default function CartPage() {
  const token = useSyncExternalStore(subscribeCustomerSession, getStoredCustomerToken, () => null);
  return <CartWorkspace key={token ?? "guest"} />;
}

function CartWorkspace() {
  const [cart, setCart] = useState<CartDTO | null>(null);
  const [vouchers, setVouchers] = useState<VoucherDTO[]>([]);
  const [voucherInput, setVoucherInput] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [voucherError, setVoucherError] = useState(false);
  const [revision, setRevision] = useState(0);
  const [pending, setPending] = useState(false);
  const inFlight = useRef(false);

  useEffect(() => {
    const controller = new AbortController();
    async function init() {
      try {
        const { activeCustomer } = await ensureCustomerBootstrap();
        const customerToken = activeCustomer.session_token;
        const current = () => !controller.signal.aborted && getStoredCustomerToken() === customerToken;
        if (!current()) return;
        const opts = { customerToken, signal: controller.signal };
        const readCart = commerceFetch<CartDTO>("/api/v1/store/cart", opts)
          .then((data) => { if (current()) setCart(data); })
          .catch((err: Error) => { if (current()) setError(err.message); })
          .finally(() => { if (current()) setLoading(false); });
        const readVouchers = commerceFetch<VoucherDTO[]>("/api/v1/store/vouchers", opts)
          .then((data) => { if (current()) setVouchers(data); })
          .catch(() => { if (current()) setVoucherError(true); });
        await Promise.all([readCart, readVouchers]);
      } catch (err) {
        if (!controller.signal.aborted) {
          setError(err instanceof Error ? err.message : "Không tải được giỏ hàng");
          setLoading(false);
        }
      }
    }
    void init();
    return () => controller.abort();
  }, [revision]);

  async function changeCart(path: string, method: string, body?: object) {
    const customerToken = getStoredCustomerToken();
    if (!customerToken || inFlight.current || loading || !cart) return;
    inFlight.current = true;
    setPending(true);
    setError(null);
    try {
      const updated = await commerceFetch<CartDTO>(path, {
        method, customerToken, ...(body && { body: JSON.stringify(body) }),
      });
      if (getStoredCustomerToken() !== customerToken) return;
      setCart(updated);
      if (path.endsWith("/voucher") && method === "POST") setVoucherInput("");
    } catch (err) {
      if (getStoredCustomerToken() !== customerToken) return;
      const unknown = mutationOutcomeUnknown(err);
      setError(unknown ? "Chưa xác định thay đổi giỏ. Đang đọc lại từ cửa hàng."
        : err instanceof Error ? err.message : "Không cập nhật được giỏ hàng.");
      try {
        const latest = await commerceFetch<CartDTO>("/api/v1/store/cart", { customerToken });
        if (getStoredCustomerToken() === customerToken) setCart(latest);
      } catch {
        if (getStoredCustomerToken() === customerToken) {
          setCart(null);
          setError("Chưa đọc được giỏ hiện tại. Hãy tải lại trước khi thay đổi tiếp.");
        }
      }
    } finally {
      inFlight.current = false;
      setPending(false);
    }
  }

  function updateQty(variantId: string, quantity: number) {
    const line = cart?.items.find((item) => item.variant_id === variantId);
    if (line && validQuantity(quantity, line.available_qty)) {
      void changeCart("/api/v1/store/cart/items/" + encodeURIComponent(variantId), "PATCH", { quantity });
    }
  }

  const removeItem = (id: string) => changeCart("/api/v1/store/cart/items/" + encodeURIComponent(id), "DELETE");
  const applyVoucher = (code: string) => changeCart("/api/v1/store/cart/voucher", "POST", { voucher_code: code });
  const clearVoucher = () => changeCart("/api/v1/store/cart/voucher", "DELETE");

  const cartCount = cart ? cart.items.reduce((s, i) => s + i.quantity, 0) : 0;

  return (
    <StoreShell cartCount={cartCount}>
      <h1 className="mb-4 text-lg font-extrabold text-slate-900">Giỏ hàng của bạn</h1>

      {error && (
        <div className="mb-4 rounded-xl border border-rose-200 bg-rose-50 px-4 py-2.5 text-xs font-semibold text-rose-700">
          {error}
          <button className="ml-2 underline" disabled={pending || loading}
            onClick={() => {
              setLoading(true);
              setError(null);
              setVoucherError(false);
              setRevision(value => value + 1);
            }}>Tải lại giỏ</button>
        </div>
      )}

      {loading ? (
        <div className="h-48 animate-pulse rounded-2xl bg-slate-200" />
      ) : !cart ? null : cart.items.length === 0 ? (
        <div className="rounded-2xl border border-slate-200 bg-white p-10 text-center">
          <p className="text-sm text-slate-600">Giỏ hàng đang trống.</p>
          <Link
            href="/"
            className="mt-4 inline-block rounded-xl bg-[#fe2c55] px-5 py-2.5 text-xs font-bold text-white"
          >
            Khám phá sản phẩm ngay
          </Link>
        </div>
      ) : (
        <div className="grid gap-4 lg:grid-cols-3">
          <div className="space-y-3 lg:col-span-2">
            {cart.items.map((item) => (
              <div
                key={item.variant_id}
                className="flex items-center gap-3 rounded-2xl border border-slate-200 bg-white p-3.5"
              >
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img
                  src={item.image_url}
                  alt={item.product_title}
                  className="h-20 w-20 shrink-0 rounded-xl bg-slate-50 object-cover"
                />
                <div className="min-w-0 flex-1">
                  <Link
                    href={`/products/${item.product_id}`}
                    className="line-clamp-1 text-sm font-bold text-slate-900 hover:text-[#fe2c55]"
                  >
                    {item.product_title}
                  </Link>
                  <p className="text-xs text-slate-500">
                    {item.variant_title} · Kho: {item.available_qty}
                  </p>
                  <div className="mt-1 flex items-baseline gap-2">
                    <span className="text-sm font-extrabold text-[#fe2c55]">
                      {formatVnd(item.unit_price_vnd)}
                    </span>
                    {item.is_flash_sale_price && (
                      <span className="rounded bg-rose-50 px-1.5 py-0.5 text-[10px] font-bold text-[#fe2c55]">
                        Giá Flash Sale
                      </span>
                    )}
                  </div>
                </div>
                <div className="flex flex-col items-end gap-2">
                  <div className="inline-flex items-center rounded-lg border border-slate-300">
                    <button
                      type="button"
                      disabled={pending}
                      aria-label="Giảm số lượng"
                      onClick={() =>
                        item.quantity > 1
                          ? void updateQty(item.variant_id, item.quantity - 1)
                          : void removeItem(item.variant_id)
                      }
                      className="px-2.5 py-1 text-xs font-bold"
                    >
                      −
                    </button>
                    <span className="min-w-6 text-center text-xs font-bold">{item.quantity}</span>
                    <button
                      type="button"
                      disabled={pending || !validQuantity(item.quantity + 1, item.available_qty)}
                      aria-label="Tăng số lượng"
                      onClick={() => void updateQty(item.variant_id, item.quantity + 1)}
                      className="px-2.5 py-1 text-xs font-bold"
                    >
                      +
                    </button>
                  </div>
                  <button
                    type="button"
                    disabled={pending}
                  onClick={() => void removeItem(item.variant_id)}
                    className="text-[11px] font-semibold text-slate-400 hover:text-rose-600"
                  >
                    Xóa
                  </button>
                </div>
              </div>
            ))}
          </div>

          <aside className="space-y-4 rounded-2xl border border-slate-200 bg-white p-4">
            <h2 className="text-sm font-extrabold text-slate-900">Mã giảm giá (Voucher)</h2>
            <div className="flex gap-2">
              <input
                value={voucherInput}
                onChange={(e) => setVoucherInput(e.target.value)}
                placeholder="Nhập mã (VD: FINSHOP30K)"
                className="w-full rounded-xl border border-slate-300 px-3 py-2 text-xs outline-none focus:border-[#fe2c55]"
              />
              <button
                type="button"
                disabled={pending}
                  onClick={() => voucherInput.trim() && void applyVoucher(voucherInput.trim())}
                className="shrink-0 rounded-xl bg-[#161823] px-3.5 py-2 text-xs font-bold text-white"
              >
                Áp dụng
              </button>
            </div>
            {voucherError && <p role="status" className="text-xs text-slate-600">Chưa tải được danh sách voucher.</p>}
            {cart.voucher_error && <p role="alert" className="text-xs text-rose-700">{cart.voucher_error}</p>}
            <div className="flex flex-wrap gap-1.5">
              {vouchers.map((v) => (
                <button
                  key={v.id}
                  type="button"
                  disabled={pending}
                  onClick={() => void applyVoucher(v.code)}
                  className="rounded-lg border border-amber-300 bg-amber-50 px-2 py-1 text-[11px] font-semibold text-amber-900 hover:bg-amber-100"
                >
                  {v.code}
                </button>
              ))}
            </div>
            {cart.applied_voucher_code && (
              <div className="flex items-center justify-between rounded-xl bg-emerald-50 px-3 py-2 text-xs text-emerald-800">
                <span>
                  Đang áp dụng: <strong>{cart.applied_voucher_code}</strong>
                </span>
                <button
                  type="button"
                  disabled={pending}
                  onClick={() => void clearVoucher()}
                  className="font-bold text-emerald-900 underline"
                >
                  Gỡ
                </button>
              </div>
            )}

            <div className="space-y-2 border-t border-slate-200 pt-3 text-sm">
              <div className="flex justify-between text-slate-600">
                <span>Tạm tính</span>
                <span>{formatVnd(cart.subtotal_vnd)}</span>
              </div>
              <div className="flex justify-between text-emerald-700">
                <span>Giảm giá voucher</span>
                <span>−{formatVnd(cart.discount_vnd)}</span>
              </div>
              <div className="flex justify-between text-slate-600">
                <span>Phí vận chuyển</span>
                <span>{cart.shipping_fee_vnd === 0 ? "Miễn phí" : formatVnd(cart.shipping_fee_vnd)}</span>
              </div>
              <div className="flex justify-between border-t border-slate-200 pt-2 text-base font-black text-slate-900">
                <span>Tổng thanh toán</span>
                <span className="text-[#fe2c55]">{formatVnd(cart.total_vnd)}</span>
              </div>
            </div>

            {pending || cart.voucher_error || !cart.items.every(item => validQuantity(item.quantity, item.available_qty)) ? (
              <p role="status" className="text-center text-xs">Kiểm tra số lượng và voucher trước khi thanh toán.</p>
            ) : <Link
              href="/checkout"
              className="block w-full rounded-xl bg-[#fe2c55] py-3 text-center text-sm font-extrabold text-white hover:bg-[#e02047]"
            >
              Tiến hành thanh toán →
            </Link>}
          </aside>
        </div>
      )}
    </StoreShell>
  );
}
