"use client";

import Link from "next/link";
import { useEffect } from "react";
import { EXPERIENCE_TOKEN_STORAGE_KEY } from "@/lib/experience-api";

/**
 * Route-level Error Boundary for /experience (Prompt 15.3 P0 Stability).
 * Prevents generic "This page couldn't load" crashes and offers clean Retry + Session Recovery.
 */
export default function ExperienceRouteError({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  useEffect(() => {
    console.error("[FinResolve /experience boundary]", error);
  }, [error]);

  const handleResetSessionAndRetry = () => {
    if (typeof window !== "undefined") {
      try {
        window.sessionStorage.removeItem(EXPERIENCE_TOKEN_STORAGE_KEY);
      } catch {
        // ignore storage errors
      }
    }
    reset();
  };

  return (
    <div className="flex min-h-screen items-center justify-center bg-[#F5F8FD] px-4 py-12 text-[#0F172A]">
      <div className="w-full max-w-lg rounded-3xl border border-[#DBEAFE] bg-white p-8 shadow-sm">
        <div className="flex h-12 w-12 items-center justify-center rounded-2xl bg-[#FEF2F2] text-[#EF4444]">
          <svg viewBox="0 0 24 24" fill="none" className="h-6 w-6" aria-hidden="true">
            <path
              d="M12 9v4m0 4h.01M10.29 3.86L1.82 18a2 2 0 001.71 3h16.94a2 2 0 001.71-3L13.71 3.86a2 2 0 00-3.42 0z"
              stroke="currentColor"
              strokeWidth="2"
              strokeLinecap="round"
              strokeLinejoin="round"
            />
          </svg>
        </div>

        <h1 className="mt-5 text-xl font-bold tracking-tight text-[#0B1739]">
          Không thể hiển thị bảng điều khiển lúc này
        </h1>
        <p className="mt-2 text-sm leading-relaxed text-[#64748B]">
          Đã xảy ra sự cố tạm thời khi tải dữ liệu giao diện. Dữ liệu kinh doanh và cơ chế giám sát
          tại máy chủ không bị ảnh hưởng. Bạn có thể thử tải lại hoặc khôi phục phiên mới.
        </p>

        {error?.message && (
          <div className="mt-4 rounded-xl border border-[#E2E8F0] bg-[#F8FAFF] px-3.5 py-2.5 text-xs text-[#475569]">
            <span className="font-semibold text-[#0B1739]">Chi tiết kỹ thuật:</span>{" "}
            {error.message.slice(0, 220)}
          </div>
        )}

        <div className="mt-6 flex flex-wrap gap-2.5">
          <button
            type="button"
            onClick={() => reset()}
            className="rounded-xl bg-[#2563EB] px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-[#1D4ED8]"
          >
            Thử tải lại ngay
          </button>
          <button
            type="button"
            onClick={handleResetSessionAndRetry}
            className="rounded-xl border border-[#BFDBFE] bg-[#EAF3FF] px-4 py-2.5 text-sm font-semibold text-[#1D4ED8] transition hover:bg-[#DBEAFE]"
          >
            Khôi phục phiên mới
          </button>
          <Link
            href="/"
            className="rounded-xl border border-[#E2E8F0] bg-white px-4 py-2.5 text-sm font-semibold text-[#475569] transition hover:bg-[#F8FAFF]"
          >
            Về trang chủ
          </Link>
        </div>
      </div>
    </div>
  );
}
