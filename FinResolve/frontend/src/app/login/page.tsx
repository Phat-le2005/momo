"use client";

import { useState, type FormEvent } from "react";
import { CredentialsForm } from "@/components/auth/CredentialsForm";
import { PORTAL_AUTH, portalDestination } from "@/lib/portal-auth";

export default function PortalLoginPage() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function signIn(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const form = event.currentTarget;
    const data = new FormData(form);
    setBusy(true);
    setError("");
    try {
      const response = await fetch(PORTAL_AUTH + "/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ username: data.get("username"), password: data.get("password") }),
        signal: AbortSignal.timeout(15000),
      });
      if (response.ok) {
        form.reset();
        const { search, hash } = window.location;
        const destination = portalDestination(new URLSearchParams(search).get("next"));
        window.location.replace(destination + (destination.includes("#") ? "" : hash));
        return;
      }
      setError(response.status === 401 || response.status === 422
        ? "Tên đăng nhập hoặc mật khẩu chưa đúng."
        : response.status === 429
          ? "Bạn đã thử nhiều lần. Vui lòng đợi một phút rồi thử lại."
          : "Cổng đăng nhập đang gián đoạn. Vui lòng thử lại.");
    } catch {
      setError("Chưa kết nối được với máy chủ. Vui lòng thử lại.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="fr-auth-page">
      <div className="fr-auth-shell">
        <div className="fr-auth-intro">
          <span className="fr-auth-brand"><span aria-hidden="true">FR</span> FinResolve AI</span>
          <div>
            <p className="fr-auth-caption">Cổng vận hành</p>
            <p className="fr-auth-tagline">Giám sát và xử lý sự cố giao dịch</p>
          </div>
        </div>
        <section className="fr-auth-card" aria-labelledby="portal-sign-in">
          <h1 id="portal-sign-in">Đăng nhập FinResolve</h1>
          <p>Dùng tài khoản vận hành được cấp để mở không gian làm việc.</p>
          <CredentialsForm busy={busy} error={error} onSubmit={signIn} />
          <a className="fr-auth-back" href="https://finresolve.online/">← Về trang chủ</a>
        </section>
      </div>
    </div>
  );
}
