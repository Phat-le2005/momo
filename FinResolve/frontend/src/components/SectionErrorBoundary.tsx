"use client";

import React from "react";

interface SectionErrorBoundaryProps {
  title: string;
  children: React.ReactNode;
}

interface SectionErrorBoundaryState {
  hasError: boolean;
  errorMessage: string | null;
}

/**
 * Component-level Error Isolation Boundary (Prompt 15.3 P0 Stability).
 * If a chart, network visualization, or analytics panel throws, only that section degrades
 * gracefully — the rest of the Business Command Center stays 100% operational.
 */
export class SectionErrorBoundary extends React.Component<
  SectionErrorBoundaryProps,
  SectionErrorBoundaryState
> {
  constructor(props: SectionErrorBoundaryProps) {
    super(props);
    this.state = { hasError: false, errorMessage: null };
  }

  static getDerivedStateFromError(error: Error): SectionErrorBoundaryState {
    return {
      hasError: true,
      errorMessage: error?.message || "Lỗi hiển thị thành phần giao diện.",
    };
  }

  componentDidCatch(error: Error): void {
    console.error(`[SectionErrorBoundary:${this.props.title}]`, error);
  }

  render() {
    if (this.state.hasError) {
      return (
        <div
          role="alert"
          className="rounded-2xl border border-[#FDE68A] bg-[#FFFBEB] p-5 text-sm text-[#92400E]"
        >
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <p className="font-bold">Tạm thời không thể hiển thị mục &ldquo;{this.props.title}&rdquo;</p>
              <p className="mt-1 text-xs text-[#B45309]">
                Các khu vực khác của bảng điều khiển vẫn hoạt động bình thường.
              </p>
            </div>
            <button
              type="button"
              onClick={() => this.setState({ hasError: false, errorMessage: null })}
              className="rounded-lg border border-[#FCD34D] bg-white px-3 py-1.5 text-xs font-semibold text-[#B45309] hover:bg-[#FEF3C7]"
            >
              Thử lại
            </button>
          </div>
        </div>
      );
    }
    return this.props.children;
  }
}
