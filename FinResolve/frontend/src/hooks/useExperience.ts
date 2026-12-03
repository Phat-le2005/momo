"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { syncExperienceSessionToLegacyStorage } from "@/lib/demo-session";
import {
  bootstrapExperience,
  computeAdaptivePollIntervalMs,
  detectOverviewToasts,
  EXPERIENCE_TOKEN_STORAGE_KEY,
  getExperienceOverview,
  isStaleResponse,
  resetExperienceSession,
  triggerExperienceScan,
  type ExperienceBootstrapResponse,
  type ExperienceOverviewResponse,
  type ExperienceToast,
} from "@/lib/experience-api";

export type UseExperienceState = {
  loading: boolean;
  error: string | null;
  bootstrap: ExperienceBootstrapResponse | null;
  overview: ExperienceOverviewResponse | null;
  scanning: boolean;
  resetting: boolean;
  toasts: ExperienceToast[];
  dismissToast: (id: string) => void;
  refreshNow: () => Promise<void>;
  scanNow: () => Promise<void>;
  resetSandbox: () => Promise<void>;
  retryBootstrap: () => Promise<void>;
  activateOperatorControl: (operatorToken: string) => Promise<boolean>;
};

export function useExperience(active = true): UseExperienceState {
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [bootstrap, setBootstrap] = useState<ExperienceBootstrapResponse | null>(null);
  const [overview, setOverview] = useState<ExperienceOverviewResponse | null>(null);
  const [scanning, setScanning] = useState(false);
  const [resetting, setResetting] = useState(false);
  const [toasts, setToasts] = useState<ExperienceToast[]>([]);

  const tokenRef = useRef<string | null>(null);
  const seenToastFingerprintsRef = useRef<Set<string>>(new Set());
  const seqRef = useRef(0);
  const appliedSeqRef = useRef(0);
  const consecutiveErrorsRef = useRef(0);
  const pollTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const pollAbortRef = useRef<AbortController | null>(null);
  const overviewRef = useRef<ExperienceOverviewResponse | null>(null);
  const mountedRef = useRef(true);

  const pushToast = useCallback((toast: ExperienceToast) => {
    setToasts((prev) => [toast, ...prev].slice(0, 4));
  }, []);

  const dismissToast = useCallback((id: string) => {
    setToasts((prev) => prev.filter((t) => t.id !== id));
  }, []);

  const clearScheduledPoll = useCallback(() => {
    if (pollTimerRef.current !== null) {
      clearTimeout(pollTimerRef.current);
      pollTimerRef.current = null;
    }
    if (pollAbortRef.current !== null) {
      pollAbortRef.current.abort();
      pollAbortRef.current = null;
    }
  }, []);

  const fetchOverviewOnce = useCallback(
    async (token: string): Promise<ExperienceOverviewResponse | null> => {
      if (pollAbortRef.current) {
        pollAbortRef.current.abort();
      }
      const controller = new AbortController();
      pollAbortRef.current = controller;
      const mySeq = ++seqRef.current;

      try {
        const data = await getExperienceOverview(token, controller.signal);
        if (controller.signal.aborted || !mountedRef.current || isStaleResponse(mySeq, appliedSeqRef.current)) {
          return null;
        }
        appliedSeqRef.current = mySeq;
        consecutiveErrorsRef.current = 0;

        const toToastInput = (ov: ExperienceOverviewResponse | null) =>
          ov
            ? {
                session_id: ov.session_id,
                world_epoch: ov.world_epoch,
                updated_at: ov.updated_at,
                kpis: ov.kpis,
                anomalies: (ov.anomalies ?? []).map((a) => ({
                  id: a.id,
                  detector_code: a.detector_code,
                  severity: a.severity,
                  lifecycle_state: a.lifecycle_state,
                  title_vi: a.rationale,
                  affected_order_id: a.affected_order_id,
                })),
                pending_approvals: (ov.approvals ?? [])
                  .filter((p) => p.status === "PROPOSED")
                  .map((p) => ({
                    id: p.proposal_id,
                    action_type: p.action_type,
                  })),
                llm_budget_exhausted: Boolean(ov.llm_budget?.exhausted),
                source_available: ov.guardian.connectivity_status !== "DISCONNECTED",
                monitor_healthy:
                  ov.guardian.worker_healthy &&
                  ov.guardian.connectivity_status === "CONNECTED" &&
                  Boolean(ov.guardian.last_scan_at),
              }
            : null;

        if (
          overviewRef.current &&
          (overviewRef.current.session_id !== data.session_id ||
            overviewRef.current.world_epoch !== data.world_epoch)
        ) {
          seenToastFingerprintsRef.current.clear();
        }
        const newToasts = detectOverviewToasts(
          toToastInput(overviewRef.current),
          toToastInput(data)!,
          seenToastFingerprintsRef.current,
        );
        if (newToasts.length > 0) {
          for (const t of newToasts) {
            if (t.dedupFingerprint) {
              seenToastFingerprintsRef.current.add(t.dedupFingerprint);
            }
          }
          // Bound dedup history to 200 entries so memory never grows unbounded
          if (seenToastFingerprintsRef.current.size > 200) {
            const recent = Array.from(seenToastFingerprintsRef.current).slice(-150);
            seenToastFingerprintsRef.current = new Set(recent);
          }
          setToasts((prev) => [...newToasts, ...prev].slice(0, 4));
        }

        overviewRef.current = data;
        setOverview(data);
        setError(null);
        return data;
      } catch (err) {
        if (controller.signal.aborted || !mountedRef.current) {
          return null;
        }
        consecutiveErrorsRef.current += 1;
        const msg =
          err instanceof Error ? err.message : "Không thể tải dữ liệu từ FinResolve Backend.";
        setError(msg);
        return null;
      }
    },
    [],
  );

  const scheduleNextPoll = useCallback(
    (token: string, latest: ExperienceOverviewResponse | null) => {
      const enqueue = (t: string, snap: ExperienceOverviewResponse | null) => {
        if (!mountedRef.current) return;
        if (typeof document !== "undefined" && document.visibilityState === "hidden") {
          return;
        }
        if (pollTimerRef.current !== null) {
          clearTimeout(pollTimerRef.current);
        }
        const delay = computeAdaptivePollIntervalMs(
          snap?.guardian.visual_state ?? null,
          snap?.guardian.queued_jobs ?? 0,
          consecutiveErrorsRef.current,
        );
        pollTimerRef.current = setTimeout(async () => {
          if (!mountedRef.current || tokenRef.current !== t) return;
          const nextData = await fetchOverviewOnce(t);
          if (mountedRef.current && tokenRef.current === t) {
            enqueue(t, nextData ?? overviewRef.current);
          }
        }, delay);
      };
      enqueue(token, latest);
    },
    [fetchOverviewOnce],
  );

  const executeBootstrap = useCallback(async () => {
    clearScheduledPoll();
    const controller = new AbortController();
    pollAbortRef.current = controller;

    try {
      const savedToken =
        typeof window !== "undefined"
          ? window.sessionStorage.getItem(EXPERIENCE_TOKEN_STORAGE_KEY)
          : null;

      const boot = await bootstrapExperience(savedToken, controller.signal);
      if (controller.signal.aborted || !mountedRef.current) return;

      tokenRef.current = boot.session.token;
      if (typeof window !== "undefined") {
        window.sessionStorage.setItem(EXPERIENCE_TOKEN_STORAGE_KEY, boot.session.token);
      }
      syncExperienceSessionToLegacyStorage(boot.session);
      setBootstrap(boot);

      const firstOverview = await fetchOverviewOnce(boot.session.token);
      if (!mountedRef.current) return;
      setLoading(false);
      scheduleNextPoll(boot.session.token, firstOverview);
    } catch (err) {
      if (controller.signal.aborted || !mountedRef.current) return;
      const msg =
        err instanceof Error ? err.message : "Không thể khởi tạo phiên trải nghiệm FinResolve.";
      setError(msg);
      setLoading(false);
    }
  }, [clearScheduledPoll, fetchOverviewOnce, scheduleNextPoll]);

  const retryBootstrap = useCallback(async () => {
    setLoading(true);
    setError(null);
    await executeBootstrap();
  }, [executeBootstrap]);

  useEffect(() => {
    if (!active) return;
    mountedRef.current = true;
    const initTimer = setTimeout(() => {
      void executeBootstrap();
    }, 0);

    const onVisibilityChange = () => {
      const token = tokenRef.current;
      if (!token) return;
      if (document.visibilityState === "hidden") {
        if (pollTimerRef.current !== null) {
          clearTimeout(pollTimerRef.current);
          pollTimerRef.current = null;
        }
      } else {
        void fetchOverviewOnce(token).then((data) => {
          if (mountedRef.current && tokenRef.current === token) {
            scheduleNextPoll(token, data ?? overviewRef.current);
          }
        });
      }
    };

    if (typeof document !== "undefined") {
      document.addEventListener("visibilitychange", onVisibilityChange);
    }

    return () => {
      mountedRef.current = false;
      clearTimeout(initTimer);
      clearScheduledPoll();
      if (typeof document !== "undefined") {
        document.removeEventListener("visibilitychange", onVisibilityChange);
      }
    };
  }, [active, clearScheduledPoll, executeBootstrap, fetchOverviewOnce, scheduleNextPoll]);

  const refreshNow = useCallback(async () => {
    const token = tokenRef.current;
    if (!token) return;
    const data = await fetchOverviewOnce(token);
    if (mountedRef.current && tokenRef.current === token) {
      scheduleNextPoll(token, data ?? overviewRef.current);
    }
  }, [fetchOverviewOnce, scheduleNextPoll]);

  const scanNow = useCallback(async () => {
    const token = tokenRef.current;
    if (!token || scanning) return;
    setScanning(true);
    try {
      const res = await triggerExperienceScan(token);
      if (!mountedRef.current) return;
      if (!res.scanned) {
        pushToast({
          id: `scan-${Date.now()}`,
          tone: "warning",
          title: "Chưa kết nối Commerce Sandbox",
          detail: "Backend chưa cấu hình Commerce binding nên chưa thể quét dữ liệu.",
        });
      } else if (res.error) {
        pushToast({
          id: `scan-${Date.now()}`,
          tone: "warning",
          title: "Quét hoàn tất kèm cảnh báo kết nối",
          detail: res.error,
        });
      } else {
        pushToast({
          id: `scan-${Date.now()}`,
          tone: "info",
          title: "Đã hoàn tất lượt quan sát mới",
          detail: `Kéo ${res.events_pulled ?? 0} sự kiện, phát hiện ${res.anomalies_detected ?? 0} bất thường.`,
        });
      }
      await refreshNow();
    } catch (err) {
      if (!mountedRef.current) return;
      pushToast({
        id: `scan-err-${Date.now()}`,
        tone: "warning",
        title: "Không thể kích hoạt lượt quét",
        detail: err instanceof Error ? err.message : "Lỗi kết nối API.",
      });
    } finally {
      if (mountedRef.current) setScanning(false);
    }
  }, [pushToast, refreshNow, scanning]);

  const resetSandbox = useCallback(async () => {
    const token = tokenRef.current;
    if (!token || resetting) return;
    setResetting(true);
    try {
      const res = await resetExperienceSession(token);
      if (!mountedRef.current) return;
      pushToast({
        id: `reset-${Date.now()}`,
        tone: "info",
        title: `Đã làm mới phiên (Epoch #${res.world_epoch})`,
        detail: "Phạm vi dữ liệu của riêng phiên này đã được làm sạch an toàn.",
      });
      await refreshNow();
    } catch (err) {
      if (!mountedRef.current) return;
      pushToast({
        id: `reset-err-${Date.now()}`,
        tone: "warning",
        title: "Không thể reset phiên",
        detail: err instanceof Error ? err.message : "Lỗi kết nối API.",
      });
    } finally {
      if (mountedRef.current) setResetting(false);
    }
  }, [pushToast, refreshNow, resetting]);

  const activateOperatorControl = useCallback(
    async (operatorToken: string): Promise<boolean> => {
      const trimmed = operatorToken.trim();
      if (!trimmed) return false;
      try {
        // Never persist raw operator secret in sessionStorage/localStorage; send only to backend
        const boot = await bootstrapExperience(tokenRef.current, undefined, trimmed);
        if (!mountedRef.current) return false;
        tokenRef.current = boot.session.token;
        if (typeof window !== "undefined") {
          window.sessionStorage.setItem(EXPERIENCE_TOKEN_STORAGE_KEY, boot.session.token);
        }
        setBootstrap(boot);
        const granted = boot.session.workspace_role === "CONTROLLER";
        if (granted) {
          pushToast({
            id: `op-ok-${Date.now()}`,
            tone: "success",
            title: "Đã kích hoạt quyền điều khiển Operator",
            detail: "Phiên hiện tại đã được cấp quyền CONTROLLER để quét và reset sandbox.",
          });
        } else {
          pushToast({
            id: `op-deny-${Date.now()}`,
            tone: "warning",
            title: "Không thể cấp quyền CONTROLLER",
            detail:
              "Mã Operator không hợp lệ hoặc sandbox dùng chung đang có phiên khác điều khiển.",
          });
        }
        await refreshNow();
        return granted;
      } catch (err) {
        if (!mountedRef.current) return false;
        pushToast({
          id: `op-err-${Date.now()}`,
          tone: "warning",
          title: "Xác thực Operator thất bại",
          detail: err instanceof Error ? err.message : "Lỗi kết nối API.",
        });
        return false;
      }
    },
    [pushToast, refreshNow],
  );

  return {
    loading,
    error,
    bootstrap,
    overview,
    scanning,
    resetting,
    toasts,
    dismissToast,
    refreshNow,
    scanNow,
    resetSandbox,
    retryBootstrap,
    activateOperatorControl,
  };
}
