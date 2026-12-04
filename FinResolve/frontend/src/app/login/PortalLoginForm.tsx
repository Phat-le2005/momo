"use client";

import { useState, type FormEvent } from "react";
import { CredentialsForm } from "@/components/auth/CredentialsForm";
import { PORTAL_AUTH } from "@/lib/portal-auth";

export function PortalLoginForm({ destination, initialError }: {
  destination: string;
  initialError: string;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(initialError);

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
        const { hash } = window.location;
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
    <CredentialsForm
      busy={busy}
      error={error}
      onSubmit={signIn}
      fallback={{ action: PORTAL_AUTH + "/form", destination }}
    />
  );
}
