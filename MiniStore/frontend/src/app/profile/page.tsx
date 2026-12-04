"use client";

import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { StoreShell } from "@/components/StoreShell";
import {
  type CustomerIdentityDTO,
  clearStoredCustomerToken,
  commerceFetch,
  ensureCustomerBootstrap,
  setStoredCustomerToken,
  getStoredCustomerToken,
  subscribeCustomerSession,
} from "@/lib/commerce-api";
import { phoneHint, validVietnamesePhone } from "@/lib/phone";

export default function ProfilePage() {
  const [active, setActive] = useState<CustomerIdentityDTO | null>(null);
  const [newName, setNewName] = useState("");
  const [newPhone, setNewPhone] = useState("");
  const [phoneError, setPhoneError] = useState(false);
  const phoneInput = useRef<HTMLInputElement>(null);
  const [newAddress, setNewAddress] = useState("");
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [revision, setRevision] = useState(0);
  const token = useSyncExternalStore(subscribeCustomerSession, getStoredCustomerToken, () => null);
  const writePending = useRef(false);
  const currentCustomer = active?.session_token === token ? active : null;

  useEffect(() => {
    let mounted = true;
    void ensureCustomerBootstrap()
      .then(({ activeCustomer }) => {
        if (mounted && getStoredCustomerToken() === activeCustomer.session_token) setActive(activeCustomer);
      })
      .catch((err: unknown) => {
        if (mounted) setNotice(err instanceof Error ? err.message : "Không đọc được phiên mua hàng.");
      });
    return () => { mounted = false; };
  }, [revision, token]);

  async function createNewGuestCustomer(e: React.FormEvent) {
    e.preventDefault();
    if (!newName.trim() || writePending.current) return;
    if (!validVietnamesePhone(newPhone)) {
      setPhoneError(true);
      phoneInput.current?.focus();
      return;
    }
    const original = getStoredCustomerToken();
    if (original && !window.confirm("Chuyển phiên sẽ mất quyền truy cập giỏ và đơn hàng của phiên hiện tại trên trình duyệt này. Tiếp tục?")) return;
    writePending.current = true;
    setBusy(true);
    setNotice(null);
    try {
      const created = await commerceFetch<CustomerIdentityDTO>("/api/v1/store/customers/guest", {
        method: "POST",
        customerToken: null,
        body: JSON.stringify({
          display_name: newName.trim(),
          phone: newPhone.trim(),
          default_address: newAddress.trim() || "TP. Hồ Chí Minh",
        }),
      });
      if (getStoredCustomerToken() !== original) return;
      setStoredCustomerToken(created.session_token);
      setActive(created);
      setNewName("");
      setNotice(
        `Đã tạo phiên khách hàng cô lập mới: ${created.display_name} (${created.id}). Giỏ hàng và đơn hàng hoàn toàn tách biệt.`,
      );
    } catch (err) {
      setNotice(err instanceof Error ? err.message : "Không thể tạo phiên khách mới");
    } finally {
      writePending.current = false;
      setBusy(false);
    }
  }

  async function handleLogoutAndReset() {
    if (writePending.current || !window.confirm("Phiên khách cũ có thể không mở lại được. Đăng xuất và tạo phiên mới?")) return;
    writePending.current = true;
    setBusy(true);
    setNotice(null);
    const original = getStoredCustomerToken();
    let revoked = false;
    try {
      if (original) {
        try {
          await commerceFetch("/api/v1/store/customers/logout", { method: "POST", customerToken: original });
          revoked = true;
        } catch {
          // Local sign-out remains distinct from confirmed server revocation.
        }
      }
      if (getStoredCustomerToken() !== original) return;
      clearStoredCustomerToken();
      const { activeCustomer } = await ensureCustomerBootstrap();
      if (getStoredCustomerToken() === activeCustomer.session_token) setActive(activeCustomer);
      setNotice(revoked ? "Đã thu hồi phiên cũ và mở phiên mới."
        : "Đã mở phiên mới trên trình duyệt. Chưa xác nhận máy chủ đã thu hồi phiên cũ.");
    } catch (err) {
      setNotice(err instanceof Error ? err.message : "Chưa tạo được phiên mới.");
    } finally {
      writePending.current = false;
      setBusy(false);
    }
  }

  return (
    <StoreShell customerName={currentCustomer?.display_name}>
      <div className="mx-auto max-w-2xl space-y-5">
        <div className="fs-card p-5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="rounded-full bg-emerald-50 px-2.5 py-0.5 text-[11px] font-bold text-emerald-700">
              PHIÊN KHÁCH HÀNG CÔ LẬP (EXPIRING SESSION)
            </span>
            <button
              type="button"
              disabled={busy}
              onClick={() => void handleLogoutAndReset()}
              className="rounded-xl border border-slate-300 px-3 py-1.5 text-xs font-bold text-slate-700 hover:border-rose-400 hover:text-rose-600 disabled:opacity-50"
            >
              Đăng xuất & Tạo phiên mới
            </button>
          </div>
          <h1 className="fs-heading mt-3">
            {currentCustomer?.display_name || "Chưa đọc được phiên khách"}
          </h1>
          <p className="mt-1 text-xs text-slate-600">
            Mã khách: <code className="font-mono">{currentCustomer?.id}</code> · SĐT: {currentCustomer?.phone} · Địa
            chỉ: {currentCustomer?.default_address}
          </p>
          <p className="mt-2 text-[11px] text-slate-500">
            Mỗi trình duyệt sở hữu một token phiên ngẫu nhiên có thời hạn và có thể thu hồi. Hệ
            thống không bao giờ công khai token của khách hàng khác trong API bootstrap.
          </p>
        </div>

        {notice && (
          <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-xs font-semibold text-emerald-800">
            {notice}
            <button disabled={busy} type="button" className="ml-2 underline" onClick={() => setRevision(value => value + 1)}>
              Đọc lại phiên
            </button>
          </div>
        )}

        <form
          onSubmit={createNewGuestCustomer}
          className="space-y-3 rounded-2xl border border-slate-200 bg-white p-5 shadow-2xs"
        >
          <h2 className="text-sm font-extrabold text-slate-900">
            Tạo phiên khách hàng mới (kiểm thử mua đồng thời / cô lập đơn hàng)
          </h2>
          <div className="grid gap-3 sm:grid-cols-2">
            <input
              required
              value={newName}
              onChange={(e) => setNewName(e.target.value)}
              placeholder="Tên hiển thị (VD: Lê Quốc Bảo)"
              className="rounded-xl border border-slate-300 px-3 py-2 text-xs outline-none focus:border-[#fe2c55]"
            />
            <div>
              <input
                ref={phoneInput}
                required
                type="tel" autoComplete="tel" maxLength={32}
                value={newPhone}
                onChange={(e) => { setNewPhone(e.target.value); setPhoneError(false); }}
                aria-label="Số điện thoại"
                aria-invalid={phoneError}
                aria-describedby={phoneError ? "profile-phone-error" : undefined}
                placeholder="Số điện thoại"
                className="w-full rounded-xl border border-slate-300 px-3 py-2 text-xs outline-none focus:border-[#fe2c55]"
              />
              {phoneError && <p id="profile-phone-error" className="mt-1 text-xs text-rose-700">{phoneHint}</p>}
            </div>
          </div>
          <input
            required
            value={newAddress}
            onChange={(e) => setNewAddress(e.target.value)}
            placeholder="Địa chỉ giao hàng mặc định"
            className="w-full rounded-xl border border-slate-300 px-3 py-2 text-xs outline-none focus:border-[#fe2c55]"
          />
          <button
            type="submit"
            disabled={busy}
            className="rounded-xl bg-[var(--fs-action)] px-4 py-2.5 text-xs font-bold text-white hover:bg-[#e02047] disabled:bg-slate-300"
          >
            Tạo & chuyển sang phiên khách mới
          </button>
        </form>
      </div>
    </StoreShell>
  );
}
