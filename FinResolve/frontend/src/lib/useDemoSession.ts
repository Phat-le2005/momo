"use client";

import { useCallback, useEffect, useState } from "react";
import { existingSession, forgetSession, getOrCreateSession } from "./demo-session";
import type { DemoSession } from "./api";
import { readableError } from "./api";

async function loadSession(existingOnly: boolean): Promise<DemoSession> {
  if (!existingOnly) return getOrCreateSession();
  const found = existingSession();
  if (!found) throw new Error("Hồ sơ cần phiên làm việc ban đầu. Quay lại Quản lý sự cố để mở đúng hồ sơ.");
  return found;
}

export function useDemoSession({ existingOnly = false } = {}) {
  const [session, setSession] = useState<DemoSession | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const reload = useCallback(async (forceNew = false): Promise<void> => {
    setLoading(true);
    setError(null);
    try {
      if (forceNew) forgetSession();
      setSession(await loadSession(existingOnly && !forceNew));
    } catch (err) {
      setSession(null);
      setError(readableError(err));
    } finally { setLoading(false); }
  }, [existingOnly]);
  useEffect(() => {
    let active = true;
    void loadSession(existingOnly)
      .then((next) => {
        if (active) {
          setSession(next);
          setError(null);
        }
      })
      .catch((err: unknown) => {
        if (active) {
          setSession(null);
          setError(readableError(err));
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => { active = false; };
  }, [existingOnly]);
  return { session, loading, error, reload };
}
