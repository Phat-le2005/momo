"use client";

import { useState } from "react";
import { forgetSession } from "@/lib/demo-session";
import { EXPERIENCE_TOKEN_STORAGE_KEY } from "@/lib/experience-api";
import { PORTAL_AUTH } from "@/lib/portal-auth";
import { IS_PRODUCTION_UI } from "@/lib/runtime-mode";

export function PortalSignOut() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(false);

  if (!IS_PRODUCTION_UI) return null;

  async function signOut() {
    setBusy(true);
    setError(false);
    try {
      const response = await fetch(PORTAL_AUTH + "/logout", {
        method: "POST",
        signal: AbortSignal.timeout(10000),
      });
      if (!response.ok) throw new Error("Logout request failed");
      try {
        forgetSession();
        window.sessionStorage.removeItem(EXPERIENCE_TOKEN_STORAGE_KEY);
      } finally {
        window.location.replace("/login");
      }
    } catch {
      setError(true);
      setBusy(false);
    }
  }

  return (
    <div>
      <button type="button" className="fr-button" disabled={busy} onClick={() => void signOut()}>
        {busy ? "Đang đăng xuất…" : "Đăng xuất"}
      </button>
      {error && <p className="mt-1 text-xs text-rose-800" role="alert">Chưa đăng xuất được. Vui lòng thử lại.</p>}
    </div>
  );
}
