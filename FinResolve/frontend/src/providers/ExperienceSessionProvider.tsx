"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import { useExperience, type UseExperienceState } from "@/hooks/useExperience";
import {
  getExperienceIncidentsSummary,
  type AnalyticsWindow,
  type ExperienceAnomaly,
  type ExperienceIncidentsSummaryResponse,
} from "@/lib/experience-api";
import {
  evaluateGuardianVisualState,
  type SignalTrackerState,
  type VisualStateSnapshot,
} from "@/lib/guardian-visual-state";
import { defaultEnvironmentName } from "@/lib/runtime-mode";

export interface ExperienceSessionContextValue extends UseExperienceState {
  sessionToken: string | null;
  worldEpoch: number;
  workspaceRole: string;
  isReadOnlyPreview: boolean;
  storefrontUrl: string;
  envName: string;
  incidentSummary: ExperienceIncidentsSummaryResponse | null;
  visualSnapshot: VisualStateSnapshot<ExperienceAnomaly>;
  timeWindow: AnalyticsWindow;
  setTimeWindow: (w: AnalyticsWindow) => void;
  focusMode: boolean;
  setFocusMode: (v: boolean) => void;
  refreshSummaryNow: () => void;
}

const ExperienceSessionContext = createContext<ExperienceSessionContextValue | null>(null);

/**
 * Single shared session & polling provider mounted at `/experience/layout.tsx` (Prompt 15.5 P0).
 * Switching between `/experience`, `/experience/incidents`, `/experience/monitoring`, etc.
 * preserves session identity, world_epoch, and polling without duplicate loops or re-bootstraps.
 */
export function ExperienceSessionProvider({ active, children }: { active: boolean; children: ReactNode }) {
  const exp = useExperience(active);
  const [timeWindow, setTimeWindow] = useState<AnalyticsWindow>("15m");
  const [focusMode, setFocusMode] = useState(false);
  const [seenTracker, setSeenTracker] = useState<SignalTrackerState | null>(null);
  const [summaryNonce, setSummaryNonce] = useState(0);
  const [incidentSummary, setIncidentSummary] = useState<ExperienceIncidentsSummaryResponse | null>(
    null,
  );

  const sessionToken = exp.bootstrap?.session.token ?? null;
  const worldEpoch = exp.overview?.world_epoch ?? exp.bootstrap?.session.world_epoch ?? 1;
  const overviewUpdatedAt = exp.overview?.updated_at ?? "";

  const visualSnapshot = useMemo(
    () =>
      evaluateGuardianVisualState<ExperienceAnomaly>(exp.overview, {
        loading: exp.loading,
        prevTracker: seenTracker,
      }),
    [exp.overview, exp.loading, seenTracker],
  );

  useEffect(() => {
    const next = visualSnapshot.nextTracker;
    if (
      !seenTracker ||
      seenTracker.scopeKey !== next.scopeKey ||
      seenTracker.seenEventIds.length !== next.seenEventIds.length
    ) {
      const delayMs = visualSnapshot.freshEventIds.length > 0 ? 2500 : 0;
      const id = setTimeout(() => setSeenTracker(next), delayMs);
      return () => clearTimeout(id);
    }
    return undefined;
  }, [visualSnapshot.nextTracker, visualSnapshot.freshEventIds.length, seenTracker]);

  useEffect(() => {
    if (!active || !sessionToken) return;
    const controller = new AbortController();
    getExperienceIncidentsSummary(sessionToken, controller.signal)
      .then((res) => {
        if (!controller.signal.aborted) setIncidentSummary(res);
      })
      .catch(() => {
        // non-blocking summary refresh
      });
    return () => controller.abort();
  }, [active, sessionToken, worldEpoch, overviewUpdatedAt, summaryNonce]);

  const refreshSummaryNow = useCallback(() => {
    setSummaryNonce((n) => n + 1);
  }, []);

  const workspaceRole =
    exp.overview?.workspace_role ??
    exp.bootstrap?.session.workspace_role ??
    exp.bootstrap?.sandbox.workspace_role ??
    "CONTROLLER";
  const isReadOnlyPreview = workspaceRole === "READ_ONLY_PREVIEW";
  const storefrontUrl = exp.bootstrap?.sandbox.storefront_url ?? process.env.NEXT_PUBLIC_FINSHOP_URL ?? "http://localhost:3100";
  const envName = exp.bootstrap?.sandbox.environment_name ?? defaultEnvironmentName();

  const value: ExperienceSessionContextValue = {
    ...exp,
    sessionToken,
    worldEpoch,
    workspaceRole,
    isReadOnlyPreview,
    storefrontUrl,
    envName,
    incidentSummary,
    visualSnapshot,
    timeWindow,
    setTimeWindow,
    focusMode,
    setFocusMode,
    refreshSummaryNow,
  };

  return (
    <ExperienceSessionContext.Provider value={value}>
      {children}
    </ExperienceSessionContext.Provider>
  );
}

export function useExperienceSession(): ExperienceSessionContextValue {
  const ctx = useContext(ExperienceSessionContext);
  if (!ctx) {
    throw new Error("useExperienceSession must be used inside ExperienceSessionProvider");
  }
  return ctx;
}
