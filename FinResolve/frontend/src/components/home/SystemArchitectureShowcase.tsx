"use client";

import { useState } from "react";

type ArchTab = "agentic" | "layers";
type FlowFocus = "all" | "fast" | "agentic";

const AGENTS = [
  { name: "Finance", role: "Thanh toán & hoàn tiền" },
  { name: "Operations", role: "Đơn hàng & tồn kho" },
  { name: "Risk", role: "Gian lận & bất thường" },
  { name: "Policy", role: "Quy tắc & giới hạn" },
] as const;

const CAPABILITIES = [
  { title: "Reasoning", sub: "Gemini Gateway" },
  { title: "Tools", sub: "Công cụ nghiệp vụ" },
  { title: "Knowledge", sub: "Dữ liệu & chính sách" },
] as const;

const PIPELINE_GATES = [
  { title: "Safety Gate", sub: "Kiểm tra chính sách" },
  { title: "Controlled Action", sub: "Phê duyệt & thực thi" },
  { title: "Verification", sub: "Đọc lại nguồn" },
  { title: "Explanation", sub: "Giải thích bằng chứng" },
] as const;

export function SystemArchitectureShowcase() {
  const [tab, setTab] = useState<ArchTab>("agentic");
  const [focus, setFocus] = useState<FlowFocus>("all");

  const fastActive = focus === "all" || focus === "fast";
  const agenticActive = focus === "all" || focus === "agentic";

  return (
    <section id="he-thong-hoat-dong" className="mx-auto max-w-6xl px-5 py-14 sm:px-8">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="text-xs font-bold uppercase tracking-wider text-[#A50064]">
            Kiến trúc &amp; Cơ chế hoạt động
          </p>
          <h2 className="mt-1.5 text-2xl font-bold tracking-tight text-[#161326] sm:text-3xl">
            Cách FinResolve AI vận hành từ sự cố đến xác minh
          </h2>
        </div>

        {/* Clean Segmented Switcher */}
        <div
          role="tablist"
          aria-label="Chuyển đổi góc nhìn kiến trúc hệ thống"
          className="inline-flex rounded-xl border border-[#E7E3EF] bg-white p-1 shadow-2xs"
        >
          <button
            type="button"
            role="tab"
            aria-selected={tab === "agentic"}
            onClick={() => setTab("agentic")}
            className={`rounded-lg px-4 py-2 text-xs font-semibold transition-all ${
              tab === "agentic"
                ? "bg-[#A50064] text-white shadow-xs"
                : "text-[#5C5770] hover:text-[#161326]"
            }`}
          >
            Luồng Agentic AI
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={tab === "layers"}
            onClick={() => setTab("layers")}
            className={`rounded-lg px-4 py-2 text-xs font-semibold transition-all ${
              tab === "layers"
                ? "bg-[#A50064] text-white shadow-xs"
                : "text-[#5C5770] hover:text-[#161326]"
            }`}
          >
            Kiến trúc 3 tầng
          </button>
        </div>
      </div>

      {/* Main Diagram Surface */}
      <div className="mt-6 overflow-hidden rounded-2xl border border-[#E7E3EF] bg-white p-5 shadow-xs sm:p-7">
        {tab === "agentic" ? (
          <div className="space-y-5">
            {/* Path Filter Controls */}
            <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#EFEBF5] pb-4">
              <p className="text-xs text-[#5C5770]">
                Chọn nhánh xử lý để xem cơ chế định tuyến thông minh giữa{" "}
                <strong className="text-[#161326]">Fast Path</strong> và{" "}
                <strong className="text-[#161326]">Đa tác tử song song</strong>.
              </p>
              <div className="inline-flex items-center gap-1.5 text-xs">
                {(
                  [
                    ["all", "Toàn luồng"],
                    ["fast", "Fast Path (0 LLM)"],
                    ["agentic", "Agentic Path"],
                  ] as const
                ).map(([key, label]) => (
                  <button
                    key={key}
                    type="button"
                    onClick={() => setFocus(key)}
                    className={`rounded-full border px-3 py-1 font-semibold transition-colors ${
                      focus === key
                        ? "border-[#D8A3C4] bg-[#FDF1F7] text-[#8F0057]"
                        : "border-[#E7E3EF] bg-[#FAF9FC] text-[#5C5770] hover:text-[#161326]"
                    }`}
                  >
                    {label}
                  </button>
                ))}
              </div>
            </div>

            {/* Step 1: Incident -> Adaptive Routing */}
            <div className="flex flex-col items-center justify-center gap-3 sm:flex-row">
              <div className="w-full rounded-xl border border-[#E7E3EF] bg-[#FAF9FC] px-4 py-3 text-center sm:w-52">
                <div className="text-[11px] font-semibold uppercase tracking-wide text-[#5C5770]">
                  Đầu vào
                </div>
                <div className="mt-0.5 text-sm font-bold text-[#161326]">Incident / Request</div>
              </div>

              <svg
                viewBox="0 0 48 16"
                className="h-4 w-10 shrink-0 rotate-90 text-[#A50064] sm:rotate-0"
                aria-hidden="true"
              >
                <line
                  x1="2"
                  y1="8"
                  x2="38"
                  y2="8"
                  stroke="currentColor"
                  strokeWidth="2"
                  className="mc-flow-connector"
                />
                <path d="M36 4 L44 8 L36 12" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
              </svg>

              <div className="w-full rounded-xl border border-[#E4BFD5] bg-[#FDF6FA] px-5 py-3 text-center sm:w-72">
                <div className="text-[11px] font-semibold uppercase tracking-wide text-[#A50064]">
                  Bộ định tuyến thích ứng
                </div>
                <div className="mt-0.5 text-sm font-bold text-[#161326]">
                  Adaptive Routing &amp; Task Selection
                </div>
              </div>
            </div>

            {/* Step 2: Dual Path (Fast Path vs Agent Orchestrator) */}
            <div className="grid gap-4 lg:grid-cols-12">
              {/* Left: Fast Path */}
              <div
                className={`flex flex-col justify-between rounded-2xl border p-5 transition-all lg:col-span-3 ${
                  fastActive
                    ? "border-emerald-200 bg-emerald-50/60 opacity-100"
                    : "border-[#E7E3EF] bg-[#FAF9FC] opacity-40"
                }`}
              >
                <div>
                  <span className="inline-flex items-center gap-1.5 rounded-full bg-white px-2.5 py-0.5 text-[11px] font-semibold text-emerald-700 ring-1 ring-emerald-200">
                    Đủ bằng chứng
                  </span>
                  <h3 className="mt-3 text-lg font-bold text-[#161326]">Fast Path</h3>
                  <p className="mt-1.5 text-xs leading-relaxed text-[#5C5770]">
                    Khớp quy tắc nghiệp vụ và bằng chứng sổ cái xác thực — xử lý tức thì không cần
                    suy luận LLM.
                  </p>
                </div>

                <div className="mt-5 rounded-xl border border-emerald-200 bg-white px-3.5 py-2.5 text-center">
                  <div className="text-base font-extrabold text-[#A50064]">0 lượt gọi LLM</div>
                  <div className="text-[11px] text-[#5C5770]">96/100 ca nghiệp vụ lõi</div>
                </div>
              </div>

              {/* Right: Agent Orchestrator + 4 Parallel Agents + Shared Memory + Support Stack */}
              <div
                className={`rounded-2xl border p-5 transition-all lg:col-span-9 ${
                  agenticActive
                    ? "border-[#E4BFD5] bg-[#FAF8FC] opacity-100"
                    : "border-[#E7E3EF] bg-[#FAF9FC] opacity-40"
                }`}
              >
                <div className="grid gap-4 md:grid-cols-12">
                  <div className="space-y-3 md:col-span-8">
                    <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-[#DFC2D6] bg-white px-4 py-2.5">
                      <div>
                        <div className="text-sm font-bold text-[#161326]">Agent Orchestrator</div>
                        <div className="text-[11px] text-[#5C5770]">
                          Điều phối điều tra đa tác tử &amp; lập kế hoạch động
                        </div>
                      </div>
                      <span className="rounded-full bg-[#FDF1F7] px-2.5 py-0.5 font-mono text-[10px] font-bold text-[#8F0057]">
                        PARALLEL
                      </span>
                    </div>

                    {/* 4 Specialist Agents */}
                    <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-4">
                      {AGENTS.map((agent) => (
                        <div
                          key={agent.name}
                          className="lp-card rounded-xl border border-[#E7E3EF] bg-white px-3 py-2.5 text-center"
                        >
                          <div className="text-xs font-bold text-[#161326]">{agent.name}</div>
                          <div className="mt-0.5 text-[11px] text-[#5C5770]">{agent.role}</div>
                        </div>
                      ))}
                    </div>

                    {/* Shared Memory */}
                    <div className="rounded-xl border border-[#E8C5D9] bg-gradient-to-r from-[#FDF1F7] to-[#F7F3FB] px-4 py-3 text-center">
                      <div className="text-xs font-bold text-[#8F0057]">
                        Shared Memory · Evidence Aggregation
                      </div>
                      <div className="mt-0.5 text-[11px] text-[#5C5770]">
                        Checkpoint · Evidence · Agent Handoff
                      </div>
                    </div>
                  </div>

                  {/* Right Column: Reasoning / Tools / Knowledge */}
                  <div className="flex flex-col justify-between gap-2.5 md:col-span-4">
                    {CAPABILITIES.map((cap) => (
                      <div
                        key={cap.title}
                        className="flex-1 rounded-xl border border-[#E7E3EF] bg-white px-3.5 py-2.5"
                      >
                        <div className="text-xs font-bold text-[#A50064]">{cap.title}</div>
                        <div className="mt-0.5 text-xs text-[#5C5770]">{cap.sub}</div>
                      </div>
                    ))}
                  </div>
                </div>
              </div>
            </div>

            {/* Step 3: Unified Verified Resolution Bar */}
            <div className="space-y-2.5 pt-1">
              <div className="flex items-center justify-center gap-2 text-xs font-semibold text-[#5C5770]">
                <span className="h-px w-12 bg-[#DFD7EA]" />
                <span>Đề xuất quyết định &amp; Chuỗi kiểm soát đầu ra</span>
                <span className="h-px w-12 bg-[#DFD7EA]" />
              </div>

              <div className="grid gap-2.5 sm:grid-cols-2 lg:grid-cols-4">
                {PIPELINE_GATES.map((gate, idx) => (
                  <div
                    key={gate.title}
                    className="relative flex items-center gap-3 rounded-xl border border-[#E7E3EF] bg-[#FAF9FC] px-4 py-3"
                  >
                    <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-[#17102A] font-mono text-[11px] font-bold text-[#F5C2DF]">
                      {idx + 1}
                    </span>
                    <div className="min-w-0">
                      <div className="text-xs font-bold text-[#161326]">{gate.title}</div>
                      <div className="text-[11px] text-[#5C5770]">{gate.sub}</div>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          </div>
        ) : (
          /* TAB 2: 3-Tier Architecture + External Integrations */
          <div className="space-y-5">
            <div className="grid gap-4 lg:grid-cols-12">
              {/* Tier 1: Frontend Tier */}
              <div className="flex flex-col justify-between rounded-2xl border border-[#E7E3EF] bg-[#FAF9FC] p-5 lg:col-span-3">
                <div>
                  <span className="inline-block rounded-full bg-[#FDF1F7] px-2.5 py-0.5 text-[11px] font-bold text-[#8F0057]">
                    Tầng 1
                  </span>
                  <h3 className="mt-2.5 text-base font-bold text-[#161326]">Frontend Tier</h3>
                  <p className="mt-1 text-xs text-[#5C5770]">Next.js · Giao diện vận hành &amp; giám sát</p>
                  <ul className="mt-4 space-y-2 text-xs text-[#3D3852]">
                    <li className="rounded-lg border border-[#E7E3EF] bg-white px-3 py-2 font-medium">
                      Incident Dashboard
                    </li>
                    <li className="rounded-lg border border-[#E7E3EF] bg-white px-3 py-2 font-medium">
                      AI Investigation &amp; Console
                    </li>
                    <li className="rounded-lg border border-[#E7E3EF] bg-white px-3 py-2 font-medium">
                      Approval &amp; Evidence
                    </li>
                    <li className="rounded-lg border border-[#E7E3EF] bg-white px-3 py-2 font-medium">
                      System Monitoring
                    </li>
                  </ul>
                </div>
              </div>

              {/* Tier 2: Backend Core */}
              <div className="rounded-2xl border border-[#E4BFD5] bg-[#FDF8FB] p-5 lg:col-span-6">
                <span className="inline-block rounded-full bg-[#A50064] px-2.5 py-0.5 text-[11px] font-bold text-white">
                  Tầng 2 · Core
                </span>
                <h3 className="mt-2.5 text-base font-bold text-[#161326]">Backend Core</h3>
                <p className="mt-1 text-xs text-[#5C5770]">
                  FastAPI · Supervisor Worker Pool · Policy Engine
                </p>

                <div className="mt-4 space-y-3">
                  <div className="rounded-xl border border-[#E7E3EF] bg-white px-4 py-3 text-center">
                    <div className="text-sm font-bold text-[#161326]">Backend API</div>
                    <div className="mt-0.5 text-xs text-[#5C5770]">
                      Authentication · Business Logic · API Services
                    </div>
                  </div>

                  <div className="grid gap-3 sm:grid-cols-2">
                    <div className="rounded-xl border border-[#E7E3EF] bg-white px-4 py-3 text-center">
                      <div className="text-xs font-bold text-[#161326]">Background Worker</div>
                      <div className="mt-0.5 text-[11px] text-[#5C5770]">
                        Continuous Monitor &amp; Job Execution
                      </div>
                    </div>
                    <div className="rounded-xl border border-[#E7E3EF] bg-white px-4 py-3 text-center">
                      <div className="text-xs font-bold text-[#161326]">Policy &amp; Security</div>
                      <div className="mt-0.5 text-[11px] text-[#5C5770]">
                        Business Constraints &amp; Safety Gate
                      </div>
                    </div>
                  </div>

                  <div className="rounded-xl bg-gradient-to-r from-[#17102A] via-[#2F1141] to-[#6D0D4E] px-4 py-3.5 text-center text-white">
                    <div className="text-sm font-bold">Agentic AI Engine</div>
                    <div className="mt-0.5 text-xs text-[#F2CCE3]">
                      Investigation · Decision · Verification
                    </div>
                  </div>
                </div>
              </div>

              {/* Tier 3: Database & Storage */}
              <div className="flex flex-col justify-between rounded-2xl border border-[#E7E3EF] bg-[#FAF9FC] p-5 lg:col-span-3">
                <div>
                  <span className="inline-block rounded-full bg-[#FDF1F7] px-2.5 py-0.5 text-[11px] font-bold text-[#8F0057]">
                    Tầng 3
                  </span>
                  <h3 className="mt-2.5 text-base font-bold text-[#161326]">
                    Database &amp; Storage
                  </h3>
                  <p className="mt-1 text-xs text-[#5C5770]">PostgreSQL · Lưu trữ bền vững &amp; kiểm toán</p>
                  <ul className="mt-4 space-y-2 text-xs text-[#3D3852]">
                    <li className="rounded-lg border border-[#E7E3EF] bg-white px-3 py-2 font-medium">
                      Business Data &amp; Ledger
                    </li>
                    <li className="rounded-lg border border-[#E7E3EF] bg-white px-3 py-2 font-medium">
                      Persistent Agent Memory
                    </li>
                    <li className="rounded-lg border border-[#E7E3EF] bg-white px-3 py-2 font-medium">
                      Evidence &amp; Audit Trail
                    </li>
                    <li className="rounded-lg border border-[#E7E3EF] bg-white px-3 py-2 font-medium">
                      Gateway &amp; System Metrics
                    </li>
                  </ul>
                </div>
              </div>
            </div>

            {/* External Integrations */}
            <div className="rounded-2xl border border-[#E7E3EF] bg-[#FAF9FC] p-4 sm:p-5">
              <div className="text-[11px] font-bold uppercase tracking-wider text-[#5C5770]">
                External Integrations · Dịch vụ tích hợp
              </div>
              <div className="mt-3 grid gap-3 sm:grid-cols-2">
                <div className="flex items-center justify-between gap-3 rounded-xl border border-[#E7E3EF] bg-white px-4 py-3">
                  <div>
                    <div className="text-sm font-bold text-[#161326]">FinShop LIVE Commerce</div>
                    <div className="mt-0.5 text-xs text-[#5C5770]">
                      Payment (Stripe Sandbox) · Order · Refund APIs
                    </div>
                  </div>
                  <span className="rounded-full bg-[#FDF1F7] px-2.5 py-0.5 text-[11px] font-semibold text-[#8F0057]">
                    Commerce API
                  </span>
                </div>
                <div className="flex items-center justify-between gap-3 rounded-xl border border-[#E7E3EF] bg-white px-4 py-3">
                  <div>
                    <div className="text-sm font-bold text-[#161326]">Google Gemini API</div>
                    <div className="mt-0.5 text-xs text-[#5C5770]">
                      LLM Reasoning · Multi-Model Quota Gateway
                    </div>
                  </div>
                  <span className="rounded-full bg-[#FDF1F7] px-2.5 py-0.5 text-[11px] font-semibold text-[#8F0057]">
                    LLM Gateway
                  </span>
                </div>
              </div>
            </div>
          </div>
        )}
      </div>
    </section>
  );
}
