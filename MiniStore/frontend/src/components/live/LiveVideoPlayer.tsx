"use client";

import { memo, useCallback, useEffect, useRef, useState } from "react";
import {
  DEFAULT_LIVE_POSTER_URL,
  resolveLiveVideoUrl,
} from "@/lib/live-helpers";
import {
  UsersIcon,
  VolumeOffIcon,
  VolumeOnIcon,
} from "@/components/live/LiveIcons";

export type LiveVideoPlayerProps = {
  sessionTitle: string;
  merchantName: string;
  hostName: string;
  participantsCount?: number | null;
  isEnded: boolean;
  fallbackImageUrl?: string | null;
  fallbackProductTitle?: string | null;
};

/**
 * Pure native HTML5 immersive livestream player (TikTok Shop Live style).
 * - Uses licensed local/configured MP4 with autoPlay, muted, loop, playsInline.
 * - Zero native browser controls, zero hover darkening, zero external video chrome.
 * - Memoized on primitive metadata so commercial polling never reloads playback.
 */
export const LiveVideoPlayer = memo(function LiveVideoPlayer({
  sessionTitle,
  merchantName,
  hostName,
  participantsCount,
  isEnded,
  fallbackImageUrl,
  fallbackProductTitle,
}: LiveVideoPlayerProps) {
  const videoRef = useRef<HTMLVideoElement>(null);
  const videoUrl = resolveLiveVideoUrl();

  const [videoFailed, setVideoFailed] = useState(false);
  const [isMuted, setIsMuted] = useState(true);

  useEffect(() => {
    const video = videoRef.current;
    if (!video || videoFailed) return;
    video.muted = true;
    const playPromise = video.play();
    if (playPromise && typeof playPromise.catch === "function") {
      playPromise.catch(() => {
        // Keep muted state; user can unmute/interact via FinShop audio button
      });
    }
  }, [videoFailed, videoUrl]);

  const toggleMute = useCallback(() => {
    const video = videoRef.current;
    if (!video) return;
    const nextMuted = !video.muted;
    video.muted = nextMuted;
    setIsMuted(nextMuted);
    if (video.paused) {
      void video.play().catch(() => {});
    }
  }, []);

  return (
    <div className="relative flex h-full min-h-[380px] w-full flex-col overflow-hidden rounded-xl bg-[#111827] text-white sm:min-h-[460px] lg:min-h-0">
      {/* Soft ambient backdrop so 9:16 video frames cleanly on wide desktop without harsh bars */}
      {fallbackImageUrl && (
        <div
          aria-hidden="true"
          className="pointer-events-none absolute inset-0 scale-110 bg-cover bg-center opacity-20 blur-2xl"
          style={{ backgroundImage: `url(${fallbackImageUrl})` }}
        />
      )}

      {/* Top FinShop-only overlay: LIVE badge, store name, viewer count, simulated label, mute toggle */}
      <div className="pointer-events-none absolute inset-x-0 top-0 z-20 flex items-start justify-between gap-2 px-3.5 pt-3">
        <div className="flex min-w-0 flex-wrap items-center gap-1.5">
          <div className="flex min-w-0 items-center gap-2 rounded-full bg-black/55 px-2.5 py-1 backdrop-blur-sm">
            <span
              className={`inline-flex shrink-0 items-center gap-1.5 rounded-full px-2 py-0.5 text-[10px] font-bold tracking-wide ${
                isEnded ? "bg-slate-600 text-slate-200" : "bg-[#E11D48] text-white"
              }`}
            >
              <span
                className={`h-1.5 w-1.5 rounded-full ${isEnded ? "bg-slate-300" : "bg-white"}`}
              />
              {isEnded ? "ĐÃ KẾT THÚC" : "LIVE"}
            </span>
            <span className="truncate text-xs font-semibold text-white">
              {merchantName || "FinShop Official"}
            </span>
          </div>

          {typeof participantsCount === "number" && (
            <span className="inline-flex items-center gap-1 rounded-full bg-black/55 px-2.5 py-1 text-[11px] font-medium text-white/95 backdrop-blur-sm">
              <UsersIcon size={12} className="text-white/90" />
              <span>{participantsCount} đang xem</span>
            </span>
          )}
        </div>

        <div className="pointer-events-auto flex shrink-0 items-center gap-1.5">
          <span className="rounded-full bg-black/55 px-2.5 py-1 text-[11px] font-medium text-slate-100 backdrop-blur-sm">
            Video mô phỏng
          </span>
          {!videoFailed && (
            <button
              type="button"
              onClick={toggleMute}
              aria-label={isMuted ? "Bật âm thanh" : "Tắt âm thanh"}
              title={isMuted ? "Bật âm thanh" : "Tắt âm thanh"}
              className="inline-flex h-8 w-8 items-center justify-center rounded-full bg-black/55 text-white backdrop-blur-sm transition-colors duration-150 hover:bg-black/75"
            >
              {isMuted ? <VolumeOffIcon size={15} /> : <VolumeOnIcon size={15} />}
            </button>
          )}
        </div>
      </div>

      {/* Main Immersive Media Stage (pointer-events-none prevents hover chrome or accidental pause) */}
      <div className="relative z-10 flex flex-1 items-center justify-center overflow-hidden">
        {!videoFailed ? (
          <video
            ref={videoRef}
            src={videoUrl}
            poster={DEFAULT_LIVE_POSTER_URL}
            autoPlay
            loop
            muted={isMuted}
            playsInline
            preload="auto"
            disablePictureInPicture
            controlsList="nodownload nofullscreen noremoteplayback"
            onError={() => setVideoFailed(true)}
            className="pointer-events-none h-full w-full select-none object-contain"
            aria-label={`Trình chiếu phiên LIVE ${sessionTitle}`}
          />
        ) : (
          <div className="flex h-full w-full flex-col items-center justify-center px-6 py-12 text-center">
            {fallbackImageUrl ? (
              <div className="relative overflow-hidden rounded-xl border border-white/15 bg-white/5 p-3 backdrop-blur-sm">
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img
                  src={fallbackImageUrl}
                  alt={fallbackProductTitle || sessionTitle}
                  className="mx-auto h-44 w-44 rounded-lg bg-white object-cover sm:h-56 sm:w-56"
                />
                {fallbackProductTitle && (
                  <p className="mt-2.5 max-w-[220px] truncate text-xs font-semibold text-white">
                    {fallbackProductTitle}
                  </p>
                )}
              </div>
            ) : (
              <div className="flex h-36 w-36 items-center justify-center rounded-2xl border border-white/15 bg-white/5 text-sm font-semibold text-slate-300">
                FinShop LIVE
              </div>
            )}
            <h2 className="mt-4 max-w-md text-sm font-semibold text-white sm:text-base">
              {sessionTitle}
            </h2>
            <p className="mt-1 max-w-sm text-xs text-slate-300">
              {hostName ? `Dẫn phiên: ${hostName} · ` : ""}
              Trình chiếu sản phẩm đang ghim trong phiên mô phỏng.
            </p>
          </div>
        )}
      </div>
    </div>
  );
});
