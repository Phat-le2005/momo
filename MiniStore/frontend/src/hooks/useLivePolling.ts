"use client";

import { useEffect, useRef, useState } from "react";
import { nextPollDelayMs } from "@/lib/live-helpers";

export type LiveConnectionState = "connecting" | "connected" | "reconnecting" | "offline";

export function useLivePolling({
  enabled,
  intervalMs = 4000,
  onPoll,
}: {
  enabled: boolean;
  intervalMs?: number;
  onPoll: (signal: AbortSignal) => Promise<void>;
}) {
  const [connectionState, setConnectionState] = useState<LiveConnectionState>("connecting");
  const onPollRef = useRef(onPoll);

  useEffect(() => {
    onPollRef.current = onPoll;
  }, [onPoll]);

  useEffect(() => {
    if (!enabled) return;

    let active = true;
    let inFlight = false;
    let consecutiveErrors = 0;
    let timer: ReturnType<typeof setTimeout> | null = null;
    let controller: AbortController | null = null;

    const clearTimer = () => {
      if (timer !== null) {
        clearTimeout(timer);
        timer = null;
      }
    };

    const scheduleNext = () => {
      if (!active) return;
      clearTimer();
      const hidden = typeof document !== "undefined" && document.visibilityState === "hidden";
      const delay = nextPollDelayMs(consecutiveErrors, hidden, intervalMs);
      timer = setTimeout(() => {
        void runPoll();
      }, delay);
    };

    const runPoll = async () => {
      if (!active || inFlight) return;
      inFlight = true;
      controller = new AbortController();
      try {
        await onPollRef.current(controller.signal);
        if (!active) return;
        consecutiveErrors = 0;
        setConnectionState("connected");
      } catch (err) {
        if (!active || controller.signal.aborted) return;
        if (err instanceof DOMException && err.name === "AbortError") return;
        consecutiveErrors += 1;
        setConnectionState(consecutiveErrors >= 3 ? "offline" : "reconnecting");
      } finally {
        inFlight = false;
        if (active) scheduleNext();
      }
    };

    const handleVisibility = () => {
      if (!active) return;
      if (document.visibilityState === "visible") {
        clearTimer();
        void runPoll();
      } else {
        scheduleNext();
      }
    };

    scheduleNext();
    document.addEventListener("visibilitychange", handleVisibility);

    return () => {
      active = false;
      clearTimer();
      controller?.abort();
      document.removeEventListener("visibilitychange", handleVisibility);
    };
  }, [enabled, intervalMs]);

  return { connectionState };
}
