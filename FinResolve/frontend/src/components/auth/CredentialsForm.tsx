"use client";

import { useState, type FormEventHandler } from "react";

export function CredentialsForm({
  fixedUsername,
  busy,
  error,
  fallback,
  onSubmit,
}: {
  fixedUsername?: string;
  busy: boolean;
  error: string;
  fallback?: { action: string; destination: string };
  onSubmit: FormEventHandler<HTMLFormElement>;
}) {
  const [visible, setVisible] = useState(false);

  return (
    <form method="post" action={fallback?.action} className="fr-auth-form" onSubmit={onSubmit} aria-busy={busy}>
      <label htmlFor="sign-in-username">Tên đăng nhập</label>
      <input
        id="sign-in-username"
        name="username"
        autoComplete="username"
        autoCapitalize="none"
        spellCheck={false}
        maxLength={128}
        defaultValue={fixedUsername}
        readOnly={fixedUsername !== undefined}
        required
      />
      <label htmlFor="sign-in-password">Mật khẩu</label>
      <div className="fr-auth-password">
        <input
          id="sign-in-password"
          name="password"
          autoComplete="current-password"
          type={visible ? "text" : "password"}
          aria-describedby={error ? "sign-in-error" : undefined}
          required
        />
        <button
          type="button"
          onClick={() => setVisible(!visible)}
          aria-label={visible ? "Ẩn mật khẩu" : "Hiện mật khẩu"}
          aria-controls="sign-in-password"
        >
          {visible ? "Ẩn" : "Hiện"}
        </button>
      </div>
      {error && <p id="sign-in-error" className="fr-auth-error" role="alert">{error}</p>}
      <button type="submit" className="fr-auth-submit" disabled={busy}>
        {busy ? "Đang đăng nhập…" : "Đăng nhập"}
      </button>
      {fallback && <input type="hidden" name="next" value={fallback.destination} />}
    </form>
  );
}
