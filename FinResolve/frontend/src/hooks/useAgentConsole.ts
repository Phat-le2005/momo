"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError } from "@/lib/api";
import { deduplicateTraceEvents, getAgentRunDetail, getConsoleOverview, getRunEventsPage, listAgentRuns,
  type AgentConsoleOverviewResponse, type AgentRunDetail, type AgentRunSummary, type TraceEventEnvelope } from "@/lib/agent-console-api";
import { bootstrapExperience, EXPERIENCE_TOKEN_STORAGE_KEY } from "@/lib/experience-api";
import { existingSession, forgetSession, getOrCreateSession } from "@/lib/demo-session";
import { selectConsoleSession, type ConsoleSessionSource } from "@/lib/agent-console-session";

type InspectorTab = "inspector" | "technical_json" | "evidence" | "tools";

export function useAgentConsole(initialRunId?: string | null, forcedSource?: ConsoleSessionSource) {
  const [token, setToken] = useState<string | null>(null);
  const [sessionSource, setSessionSource] = useState<ConsoleSessionSource>(forcedSource ?? "guardian");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [overview, setOverview] = useState<AgentConsoleOverviewResponse | null>(null);
  const [runs, setRuns] = useState<AgentRunSummary[]>([]);
  const [totalRuns, setTotalRuns] = useState(0);
  const [page, setPage] = useState(1);
  const [hasMoreRuns, setHasMoreRuns] = useState(false);
  const [selectedRunId, setSelectedRunId] = useState<string | null>(initialRunId || null);
  const [runDetail, setRunDetail] = useState<AgentRunDetail | null>(null);
  const [events, setEvents] = useState<TraceEventEnvelope[]>([]);
  const [selectedStepId, setSelectedStepId] = useState<string | null>("step_trigger");
  const [selectedEventId, setSelectedEventId] = useState<string | null>(null);
  const [activeInspectorTab, setActiveInspectorTab] = useState<InspectorTab>("inspector");
  const [statusFilter, updateStatus] = useState("ALL");
  const [searchTerm, updateSearch] = useState("");
  const [actorFilter, setActorFilter] = useState("ALL");
  const [isPaused, setIsPaused] = useState(false);
  const [refresh, setRefresh] = useState(0);
  const [isReplayMode, setIsReplayMode] = useState(false);
  const [replayStep, setReplayStepState] = useState(0);
  const [isReplayPlaying, setIsReplayPlaying] = useState(false);
  const [isConnected, setIsConnected] = useState(false);
  const cursor = useRef(0);
  const scope = useRef<string | null>(null);
  const eventsRef = useRef<TraceEventEnvelope[]>([]);

  const restoreRun = useCallback((id: string | null) => {
    cursor.current = 0;
    eventsRef.current = [];
    setEvents([]); setRunDetail(null); setSelectedRunId(id);
    setSelectedEventId(null); setSelectedStepId("step_trigger");
    setIsReplayMode(false); setIsReplayPlaying(false); setReplayStepState(0);
  }, []);

  const selectRun = useCallback((id: string | null) => {
    restoreRun(id);
    const url = new URL(window.location.href);
    if (url.searchParams.get("run") === id) return;
    if (id) url.searchParams.set("run", id); else url.searchParams.delete("run");
    window.history.replaceState(null, "", url);
  }, [restoreRun]);

  useEffect(() => {
    let active = true;
    void Promise.resolve().then(async () => {
      if (!active) return;
      const currentUrl = new URL(window.location.href);
      const linked = currentUrl.searchParams.get("run");
      if (linked) restoreRun(linked);
      const linkedCase = currentUrl.searchParams.get("case");
      if (linkedCase) updateSearch(linkedCase);
      const requestedSource = forcedSource ?? currentUrl.searchParams.get("source");
      if (forcedSource && currentUrl.searchParams.get("source") !== forcedSource) {
        currentUrl.searchParams.set("source", forcedSource);
        window.history.replaceState(null, "", currentUrl);
      }
      const chosen = selectConsoleSession(
        requestedSource,
        window.sessionStorage.getItem(EXPERIENCE_TOKEN_STORAGE_KEY),
        existingSession()?.token ?? null,
      );
      setSessionSource(chosen.source);
      if (chosen.token) { setToken(chosen.token); return; }
      if (chosen.source === "mission-control") {
        const mission = await getOrCreateSession();
        if (active) setToken(mission.token);
      } else {
        // Reuse Guardian without acquiring another controller or replacing the demo session.
        const boot = await bootstrapExperience(null);
        if (!active) return;
        window.sessionStorage.setItem(EXPERIENCE_TOKEN_STORAGE_KEY, boot.session.token);
        setToken(boot.session.token);
      }
    }).catch(e => { if (active) { setError(String(e)); setLoading(false); } });
    const onPop = () => restoreRun(new URL(window.location.href).searchParams.get("run"));
    window.addEventListener("popstate", onPop);
    return () => { active = false; window.removeEventListener("popstate", onPop); };
  }, [restoreRun, forcedSource]);

  useEffect(() => {
    if (!token || isPaused || isReplayMode) return;
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout> | undefined;
    let active = true;
    async function tick() {
      let delay = 4000;
      try {
        const signal = controller.signal;
        const [ov, list] = await Promise.all([getConsoleOverview(token!, signal),
          listAgentRuns(token!, {status:statusFilter, search:searchTerm, page, pageSize:20, signal})]);
        if (!active) return;
        const nextScope = `${ov.session_id}:${ov.world_epoch}`;
        if (scope.current && scope.current !== nextScope) {
          scope.current = nextScope; selectRun(null); setOverview(ov); return;
        }
        scope.current = nextScope;
        setOverview(ov); setRuns(list.runs); setTotalRuns(list.total_count); setHasMoreRuns(list.has_more);
        if (!selectedRunId && list.runs.length) { selectRun(list.runs[0].run_id); return; }
        if (selectedRunId) {
          let detail: AgentRunDetail;
          try {
            detail = await getAgentRunDetail(token!, selectedRunId, signal);
          } catch (detailErr) {
            if (detailErr instanceof ApiError && detailErr.status === 404) {
              selectRun(list.runs[0]?.run_id ?? null);
              return;
            }
            throw detailErr;
          }
          if (!active) return;
          let merged = deduplicateTraceEvents(eventsRef.current, detail.events);
          let next = Math.max(cursor.current, ...detail.events.map(e => e.seq), 0);
          let more = true;
          while (more && active) {
            const delta = await getRunEventsPage(token!, selectedRunId, next, 200, signal);
            if (!active) return;
            merged = deduplicateTraceEvents(merged, delta.events);
            const after = delta.next_cursor ?? next;
            if (delta.has_more && after <= next) throw new Error("Cursor không tiến lên; chưa thể đọc hết lịch sử.");
            next = after; more = delta.has_more;
          }
          if (!active) return;
          cursor.current = next; eventsRef.current = merged;
          setRunDetail(detail); setEvents(merged);
          delay = ["RUNNING", "QUEUED"].includes(detail.summary.status) ? 1500 : 4000;
        }
        setIsConnected(true); setError(null);
      } catch (e) {
        if (!active) return;
        if (e instanceof ApiError && e.status === 401) {
          try {
            selectRun(null);
            if (sessionSource === "mission-control") {
              forgetSession();
              const fresh = await getOrCreateSession();
              if (active) { setError(null); setToken(fresh.token); }
            } else {
              window.sessionStorage.removeItem(EXPERIENCE_TOKEN_STORAGE_KEY);
              const boot = await bootstrapExperience(null);
              if (active) {
                window.sessionStorage.setItem(EXPERIENCE_TOKEN_STORAGE_KEY, boot.session.token);
                setError(null);
                setToken(boot.session.token);
              }
            }
            return;
          } catch {
            // Fall through to surface the original error if session recovery fails.
          }
        }
        setIsConnected(false);
        setError(e instanceof Error ? e.message : "Không đọc được dữ liệu. Nếu phiên hết hạn, hãy khởi tạo lại phiên.");
        delay = 6000;
      } finally {
        if (active) { setLoading(false); timer = setTimeout(tick, delay); }
      }
    }
    void tick();
    return () => { active = false; controller.abort(); if (timer) clearTimeout(timer); };
  }, [token, sessionSource, selectedRunId, statusFilter, searchTerm, page, isPaused, isReplayMode, refresh, selectRun]);

  useEffect(() => {
    if (!isReplayMode || !isReplayPlaying) return;
    const timer = setTimeout(() => {
      if (replayStep >= events.length) setIsReplayPlaying(false);
      else setReplayStepState(replayStep + 1);
    }, 1200);
    return () => clearTimeout(timer);
  }, [isReplayMode, isReplayPlaying, replayStep, events.length]);

  const selectStep = (id: string | null) => {
    setSelectedStepId(id);
    setSelectedEventId(runDetail?.flow_steps.find(s => s.id === id)?.event_ids[0] ?? null);
  };
  const selectEvent = (id: string | null) => {
    setSelectedEventId(id);
    const step = runDetail?.flow_steps.find(s => id && s.event_ids.includes(id));
    if (step) setSelectedStepId(step.id);
  };

  return {loading, error, overview, runs, totalRuns, selectedRunId, runDetail, sessionSource,
    changeSessionSource:(source:ConsoleSessionSource) => {
      const url = new URL(window.location.href);
      url.searchParams.set("source", source);
      url.searchParams.delete("run");
      url.searchParams.delete("case");
      // Reload clears every trace cursor/selection before reading the other authorized scope.
      window.location.assign(url.toString());
    },
    events: isReplayMode ? events.slice(0, replayStep) : events, selectedStepId, selectedEventId,
    activeInspectorTab, statusFilter, searchTerm, actorFilter, isPaused, isConnected,
    page, hasMoreRuns, setPage, isReplayMode, replayStep, isReplayPlaying, totalReplaySteps:events.length,
    selectRun, selectStep, selectEvent, setActiveInspectorTab, setActorFilter,
    setStatusFilter:(s:string) => { updateStatus(s); setPage(1); },
    setSearchTerm:(s:string) => { updateSearch(s); setPage(1); },
    togglePause:() => setIsPaused(v => !v),
    refreshNow:async () => { setIsPaused(false); setRefresh(v => v+1); },
    enterReplay:() => { setIsReplayMode(true); setReplayStepState(Math.min(1, events.length)); setIsReplayPlaying(false); },
    exitReplay:() => { setIsReplayMode(false); setIsReplayPlaying(false); },
    toggleReplayPlay:() => { if (replayStep >= events.length) setReplayStepState(0); setIsReplayPlaying(v => !v); },
    setReplayStep:(n:number) => setReplayStepState(Math.max(0, Math.min(n, events.length))),
    stepReplayForward:() => setReplayStepState(n => Math.min(n+1, events.length)),
    stepReplayBackward:() => setReplayStepState(n => Math.max(n-1, 0))};
}
