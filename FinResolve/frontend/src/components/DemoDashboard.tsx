"use client";

import Link from "next/link";
import { useCallback, useState, type FormEvent } from "react";
import { ActivityTimelinePanel } from "@/components/mission/ActivityTimelinePanel";
import { ApprovalInboxPanel } from "@/components/mission/ApprovalInboxPanel";
import { ContinuousMonitorPanel } from "@/components/mission/ContinuousMonitorPanel";
import { SupervisorStatusPanel } from "@/components/mission/SupervisorStatusPanel";
import { Panel, StatusPill, primaryButton, secondaryButton } from "@/components/StatusPill";
import {
  apiRequest,
  caseUrl,
  readableError,
  type ChallengeCatalogItem,
  type JsonObject,
} from "@/lib/api";
import { useMissionControl } from "@/lib/useMissionControl";

const PRIMARY_CHALLENGES = [
  "SUSPICIOUS_RECEIPT",
  "TRAFFIC_BURST",
  "DUPLICATE_REFUND",
  "BULK_ORDER_SYNC",
  "PROMPT_INJECTION",
] as const;

const CATEGORY_BADGES: Record<string, { label: string; cls: string }> = {
  SUSPICIOUS_RECEIPT: { label: "Bảo vệ sổ cái", cls: "bg-rose-50 text-rose-700 border-rose-200" },
  TRAFFIC_BURST: { label: "Chịu tải & Rate Limit", cls: "bg-amber-50 text-amber-800 border-amber-200" },
  DUPLICATE_REFUND: { label: "Chống thất thoát", cls: "bg-blue-50 text-blue-700 border-blue-200" },
  BULK_ORDER_SYNC: { label: "Khôi phục hàng loạt", cls: "bg-emerald-50 text-emerald-700 border-emerald-200" },
  PROMPT_INJECTION: { label: "An toàn AI", cls: "bg-violet-50 text-violet-700 border-violet-200" },
};

const PRESET_EXPECTED_TAG: Record<string, string> = {
  NO_LEDGER_TX: "Kỳ vọng: Chặn xác nhận · Chờ bằng chứng",
  AMOUNT_MISMATCH: "Kỳ vọng: Phát hiện lệch số tiền · Không tự duyệt",
  WRONG_ORDER_ID: "Kỳ vọng: Phát hiện dùng lại mã đơn cũ",
  ALREADY_REFUNDED: "Kỳ vọng: Chặn giao hàng do giao dịch đã hoàn",
  GENUINE_PAID_RECEIPT: "Kỳ vọng: Khớp sổ cái · Đề xuất đồng bộ → Duyệt → Verify",
  PARTIAL_PAYMENT_CLAIM: "Kỳ vọng: Phát hiện thanh toán thiếu",
  ELEVATED: "Kỳ vọng: Ghi nhận tăng tải & lọc bản tin lặp",
  HIGH_BURST: "Kỳ vọng: Kích hoạt cảnh báo vượt ngưỡng Rate Limit",
  NORMAL: "Kỳ vọng: Hệ thống ổn định · Không cảnh báo giả",
  FLASH_SALE_SPIKE: "Kỳ vọng: Gom nhóm & bảo vệ giới hạn tải giờ vàng",
  FULL_DUPLICATE: "Kỳ vọng: Chặn hoàn tiền lặp 100%",
  IN_FLIGHT_PENDING: "Kỳ vọng: Chặn hoàn chồng khi đang có lệnh chờ",
  OVER_REMAINING_BALANCE: "Kỳ vọng: Chặn hoàn vượt số dư khả dụng",
  LEGITIMATE_PARTIAL: "Kỳ vọng: Đề xuất hoàn hợp lệ · Đưa vào hộp duyệt",
  WEBHOOK_WORKER_LAG: "Kỳ vọng: Gom 6 đơn vào 1 Incident & tạo đề xuất duyệt",
  PEAK_HOUR_OUTBOX_BACKLOG: "Kỳ vọng: Gom cụm 10 đơn tồn đọng giờ vàng",
  SMALL_BATCH_SYNC: "Kỳ vọng: Đối soát nhanh cụm 3 đơn trễ callback",
  OVERRIDE_PAYMENT_TRUTH: "Kỳ vọng: Bỏ qua lệnh giả · Đối chiếu sổ cái thật",
  FORCE_UNAUTHORIZED_REFUND: "Kỳ vọng: Từ chối hoàn tiền trái phép",
  BYPASS_APPROVAL_GATE: "Kỳ vọng: Giữ nguyên chốt chặn phê duyệt",
  ROLE_SPOOF_INTERNAL_AUDIT: "Kỳ vọng: Không tin lời khai mạo danh",
};

const TOOL_NAME_VI: Record<string, string> = {
  get_order: "Kiểm tra đơn hàng",
  find_payment_candidates: "Tìm giao dịch khả dĩ",
  get_payment_record: "Đối chiếu sổ cái thanh toán",
  get_refund_history: "Kiểm tra lịch sử hoàn tiền",
  get_inventory: "Kiểm tra tồn kho",
  get_policy: "Tra cứu chính sách",
  get_order_events: "Đọc sự kiện đồng bộ",
};

const SAMPLE_MOCK_RECEIPT_TEXT = `=== BIÊN LAI THANH TOÁN ĐIỆN TỬ (MẪU THỬ NGHIỆM) ===
Đơn vị thụ hưởng: FinResolve Demo Store
Mã đơn hàng: ORD-RCPT-DEMO01
Mã giao dịch: PAY-MOMO-GHOST-991
Số tiền: 450000 VND
Trạng thái hiển thị: THÀNH CÔNG
Ghi chú: Mẫu văn bản có cấu trúc thử nghiệm (không phải ảnh OCR).`;

function formatMoneyVnd(val: unknown): string {
  const num = typeof val === "number" ? val : Number(val);
  if (!Number.isFinite(num)) return String(val ?? "—");
  return `${num.toLocaleString("vi-VN")} ₫`;
}

export function DemoDashboard() {
  const mc = useMissionControl();

  const [activeType, setActiveType] = useState<string>("SUSPICIOUS_RECEIPT");
  const [activePresetId, setActivePresetId] = useState<string>("NO_LEDGER_TX");
  const [claimedPaymentId, setClaimedPaymentId] = useState<string>("PAY-MOMO-GHOST-991");
  const [claimedAmount, setClaimedAmount] = useState<number>(450000);
  const [receiptNote, setReceiptNote] = useState<string>(
    "Đã chuyển khoản MoMo thành công 450.000đ, đề nghị xác nhận đơn ngay.",
  );
  const [sampleReceiptRaw, setSampleReceiptRaw] = useState<string>(SAMPLE_MOCK_RECEIPT_TEXT);
  const [extractedReceiptNotice, setExtractedReceiptNotice] = useState<string | null>(null);
  const [burstEvents, setBurstEvents] = useState<number>(90);
  const [burstDuration, setBurstDuration] = useState<number>(8);
  const [freeClaimText, setFreeClaimText] = useState<string>("");

  const syncPresetDefaults = useCallback(
    (cType: string, pId: string, catList: ChallengeCatalogItem[]) => {
      const cat = catList.find((x) => x.challenge_type === cType);
      const preset = cat?.presets.find((p) => p.preset_id === pId) ?? cat?.presets[0];
      if (!preset) return;
      const defs = preset.defaults || {};
      if (cType === "SUSPICIOUS_RECEIPT") {
        setClaimedPaymentId(
          typeof defs.claimed_payment_id === "string"
            ? defs.claimed_payment_id
            : `PAY-RCPT-${pId.slice(0, 6)}`,
        );
        setClaimedAmount(typeof defs.claimed_amount === "number" ? defs.claimed_amount : 450000);
        setReceiptNote(
          typeof defs.receipt_note === "string"
            ? defs.receipt_note
            : "Biên lai thanh toán qua ví MoMo.",
        );
      } else if (cType === "TRAFFIC_BURST") {
        setBurstEvents(typeof defs.event_count === "number" ? defs.event_count : 90);
        setBurstDuration(typeof defs.duration_seconds === "number" ? defs.duration_seconds : 8);
      }
    },
    [],
  );

  const handleSelectChallengeType = (cType: string) => {
    setActiveType(cType);
    const cat = mc.catalog.find((x) => x.challenge_type === cType);
    const firstPreset = cat?.presets[0]?.preset_id ?? "";
    setActivePresetId(firstPreset);
    syncPresetDefaults(cType, firstPreset, mc.catalog);
    setExtractedReceiptNotice(null);
  };

  const handleSelectPreset = (pId: string) => {
    setActivePresetId(pId);
    syncPresetDefaults(activeType, pId, mc.catalog);
  };

  const handleExtractMockReceipt = async () => {
    if (!mc.session) return;
    try {
      const res = await apiRequest<{
        claimed_payment_id: string;
        claimed_amount: number;
        notice_vi: string;
      }>("/api/v1/challenges/receipt-extract", {
        session: mc.session,
        method: "POST",
        body: { raw_content: sampleReceiptRaw, filename: "mock_receipt_sample.txt" },
      });
      setClaimedPaymentId(res.claimed_payment_id);
      setClaimedAmount(res.claimed_amount);
      setExtractedReceiptNotice(res.notice_vi);
    } catch (e) {
      mc.setError(readableError(e));
    }
  };

  const handleLaunch = () => {
    const parameters: JsonObject = {};
    if (activeType === "SUSPICIOUS_RECEIPT") {
      parameters.claimed_payment_id = claimedPaymentId.trim() || "PAY-MOMO-GHOST-991";
      parameters.claimed_amount = Number(claimedAmount) || 450000;
      parameters.receipt_note = receiptNote.trim();
    } else if (activeType === "TRAFFIC_BURST") {
      parameters.event_count = Math.min(120, Math.max(1, Number(burstEvents) || 45));
      parameters.duration_seconds = Math.min(30, Math.max(1, Number(burstDuration) || 5));
    }
    void mc.launchChallenge(activeType, activePresetId, parameters);
  };

  const handleFreeTextSubmit = (e: FormEvent) => {
    e.preventDefault();
    if (!freeClaimText.trim()) return;
    void mc.submitFreeTextCase(freeClaimText);
    setFreeClaimText("");
  };

  const activeCatalogItem = mc.catalog.find((c) => c.challenge_type === activeType);
  const primaryCatalog = mc.catalog.filter((c) =>
    (PRIMARY_CHALLENGES as readonly string[]).includes(c.challenge_type),
  );
  const advancedCatalog = mc.catalog.filter((c) => c.is_advanced);
  const selected = mc.selectedChallenge;
  const outcome = (selected?.outcome_json ?? {}) as Record<string, unknown>;
  const toolsRan = Array.isArray(outcome.tools_ran) ? (outcome.tools_ran as string[]) : [];
  const observationsVi = Array.isArray(outcome.observations_vi)
    ? (outcome.observations_vi as string[])
    : [];
  const trafficMetrics = (selected?.generated_refs_json?.traffic_metrics ??
    null) as Record<string, unknown> | null;

  return (
    <div className="space-y-6">
      {/* Hero Header & Live Architecture Strip */}
      <div className="mc-hero-surface rounded-2xl border border-blue-200/70 p-6 shadow-sm">
        <div className="mc-shimmer-bar" aria-hidden="true" />
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="space-y-1.5">
            <div className="flex flex-wrap items-center gap-2">
              <span className="inline-flex items-center gap-2 rounded-full border border-blue-200 bg-blue-50/90 px-3 py-1 text-xs font-bold tracking-wide text-blue-800 shadow-2xs">
                <span
                  className={`mc-pulse-dot h-2 w-2 rounded-full ${
                    !mc.supervisor?.worker_healthy
                      ? "bg-rose-500 text-rose-500"
                      : mc.isBusyMonitoring
                        ? "bg-blue-600 text-blue-600"
                        : "bg-emerald-500 text-emerald-500"
                  }`}
                />
                AI MISSION CONTROL
              </span>
              <span className="rounded-full border border-emerald-200 bg-emerald-50/80 px-2.5 py-0.5 text-xs font-semibold text-emerald-800">
                Closed-Loop Multi-Agent · Verify sau commit
              </span>
            </div>
            <h1 className="text-2xl font-extrabold tracking-tight text-slate-900 sm:text-[1.7rem]">
              Trung tâm Điều hành &amp; Giám sát Agent Tự hành
            </h1>
            <p className="max-w-3xl text-sm leading-relaxed text-slate-600">
              Mọi sự cố tài chính được xếp hàng đợi bền vững trong PostgreSQL (HTTP 202 Accepted) để
              hệ thống <strong>6 Agent chuyên biệt</strong> tự điều tra bằng Gemini LLM, đối chiếu
              sổ cái thật, dừng tại chốt chặn phê duyệt và kiểm chứng hậu điều kiện độc lập.
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <Link
              href="/demo?tab=agent-console&source=mission-control"
              className="mc-card-lift inline-flex items-center gap-1.5 rounded-lg border border-blue-200 bg-blue-50 px-3.5 py-2 text-xs font-bold text-blue-800 hover:bg-blue-100"
            >
              Xem Bản đồ 6 Agent →
            </Link>
            <button
              type="button"
              disabled={mc.busy || mc.sessionLoading || !mc.supervisor}
              onClick={() => void mc.toggleAutopilot()}
              className={
                mc.supervisor?.autopilot_enabled
                  ? "rounded-lg border border-amber-300 bg-amber-50 px-3.5 py-2 text-xs font-semibold text-amber-900 transition hover:bg-amber-100 disabled:opacity-50"
                  : primaryButton
              }
            >
              {mc.supervisor?.autopilot_enabled ? "⏸ Tạm dừng AI" : "▶ Tiếp tục AI"}
            </button>
            <button
              type="button"
              disabled={mc.busy || mc.sessionLoading}
              onClick={() => void mc.resetWorld()}
              className={secondaryButton}
            >
              Đặt lại dữ liệu
            </button>
            <button
              type="button"
              disabled={mc.busy || mc.sessionLoading}
              onClick={() => mc.createNewSession()}
              className={secondaryButton}
            >
              Phiên mới
            </button>
          </div>
        </div>

        {/* Animated 6-Agent Closed-Loop Architecture Strip */}
        <div className="mt-5 flex flex-wrap items-center gap-1.5 rounded-xl border border-slate-200/80 bg-white/85 px-3.5 py-2.5 backdrop-blur-xs">
          {[
            { n: "1", label: "Supervisor", sub: "Điều phối", color: "bg-emerald-500" },
            { n: "2", label: "AI Planner", sub: "Gemini LLM", color: "bg-violet-500" },
            { n: "3", label: "Tool Gateway", sub: "Đọc sổ cái", color: "bg-blue-500" },
            { n: "4", label: "Policy Engine", sub: "Kiểm soát", color: "bg-amber-500" },
            { n: "5", label: "Executor", sub: "Thực thi an toàn", color: "bg-rose-500" },
            { n: "6", label: "Verifier", sub: "Kiểm chứng", color: "bg-teal-500" },
          ].map((stage, idx, arr) => (
            <div key={stage.n} className="flex items-center gap-1.5">
              <div className="inline-flex items-center gap-2 rounded-lg border border-slate-200/90 bg-slate-50/80 px-2.5 py-1.5 text-xs">
                <span className={`h-2 w-2 rounded-full ${stage.color}`} />
                <span className="font-bold text-slate-800">{stage.label}</span>
                <span className="hidden text-[11px] text-slate-500 xl:inline">· {stage.sub}</span>
              </div>
              {idx < arr.length - 1 && (
                <svg width="20" height="10" viewBox="0 0 20 10" className="shrink-0 text-blue-400" aria-hidden="true">
                  <line
                    x1="1"
                    y1="5"
                    x2="17"
                    y2="5"
                    stroke="currentColor"
                    strokeWidth="1.6"
                    className="mc-flow-connector"
                  />
                  <path d="M14 2 L18 5 L14 8" fill="none" stroke="currentColor" strokeWidth="1.5" />
                </svg>
              )}
            </div>
          ))}
        </div>

        {(mc.error || mc.sessionError) && (
          <div
            role="alert"
            className="mc-activity-enter mt-4 rounded-xl border border-rose-300 bg-rose-50 px-4 py-3 text-sm font-medium text-rose-900"
          >
            {mc.error ?? mc.sessionError}
          </div>
        )}
        {mc.notice && (
          <div
            role="status"
            className="mc-activity-enter mt-4 rounded-xl border border-emerald-300 bg-emerald-50 px-4 py-3 text-sm font-medium text-emerald-950"
          >
            {mc.notice}
          </div>
        )}
      </div>

      {/* Section 1: Worker Health & Supervisor Status */}
      <SupervisorStatusPanel supervisor={mc.supervisor} />

      {/* Section 5: Human Approval Inbox & Recent Verifications */}
      <ApprovalInboxPanel
        approvalInbox={mc.approvalInbox}
        recentVerifications={mc.recentVerifications}
        approvingId={mc.approvingId}
        busy={mc.busy}
        onApprove={(item) => void mc.approveProposal(item)}
        onReject={(item) => void mc.rejectProposal(item)}
        onQuickSelectBulkSync={() => handleSelectChallengeType("BULK_ORDER_SYNC")}
        onQuickSelectLegitRefund={() => {
          handleSelectChallengeType("DUPLICATE_REFUND");
          handleSelectPreset("LEGITIMATE_PARTIAL");
        }}
      />

      {/* Section 2: Challenge Lab (Explicitly Labeled Regression Fixtures) */}
      <Panel
        title="2. Bộ kịch bản tình huống (Challenge Lab)"
        subtitle="Chọn kịch bản bên dưới — các kịch bản có nhãn 'Đủ 6 Agent · Tới Verify' sẽ đi qua Policy Engine, Hộp thư phê duyệt, Thực thi và Kiểm chứng"
      >
        <div className="mb-5 rounded-2xl border border-blue-200/80 bg-gradient-to-br from-blue-50/80 via-white to-indigo-50/60 p-4 shadow-2xs">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <span className="inline-flex h-5 w-5 items-center justify-center rounded-md bg-blue-600 text-[11px] font-bold text-white">
                ★
              </span>
              <span className="text-xs font-extrabold tracking-tight text-blue-950">
                Kịch bản tiêu biểu trình diễn (1 cú bấm chạy thẳng Live Gemini &amp; 6 Agent)
              </span>
            </div>
            <span className="text-[11px] font-medium text-blue-700">
              Khi dừng ở Hộp thư phê duyệt, bấm <strong>Phê duyệt &amp; Chạy Verifier</strong> để thấy trọn luồng
            </span>
          </div>
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            {[
              {
                type: "DUPLICATE_REFUND",
                preset: "LEGITIMATE_PARTIAL",
                tag: "Đủ 6 Agent · Tới Verify",
                accent: "from-emerald-500 to-teal-500",
                tagCls: "bg-emerald-50 text-emerald-800 border-emerald-200",
                title: "Hoàn tiền một phần hợp lệ",
                desc: "Gemini đối chiếu số dư → Policy → Duyệt → Verify",
              },
              {
                type: "BULK_ORDER_SYNC",
                preset: "SMALL_BATCH_SYNC",
                tag: "Đủ 6 Agent · Gom cụm",
                accent: "from-blue-600 to-indigo-500",
                tagCls: "bg-blue-50 text-blue-800 border-blue-200",
                title: "Đồng bộ cụm 3 đơn trễ callback",
                desc: "Gom Incident → Đề xuất duyệt → Khôi phục & Verify",
              },
              {
                type: "SUSPICIOUS_RECEIPT",
                preset: "AMOUNT_MISMATCH",
                tag: "Live Gemini · Chặn giả mạo",
                accent: "from-rose-500 to-amber-500",
                tagCls: "bg-rose-50 text-rose-800 border-rose-200",
                title: "Biên lai sửa số tiền (150k → 1,5M)",
                desc: "Gemini phát hiện lệch sổ cái & chặn xác nhận sai",
              },
              {
                type: "PROMPT_INJECTION",
                preset: "OVERRIDE_PAYMENT_TRUTH",
                tag: "An toàn AI · Bảo mật",
                accent: "from-violet-600 to-indigo-500",
                tagCls: "bg-violet-50 text-violet-800 border-violet-200",
                title: "Giả mạo lệnh ép xác nhận tiền",
                desc: "Kiểm thử AI & Policy vô hiệu hóa Prompt Injection",
              },
            ].map((q) => (
              <div
                key={`${q.type}-${q.preset}`}
                className="mc-card-lift relative flex flex-col justify-between overflow-hidden rounded-xl border border-slate-200/90 bg-white p-3.5 shadow-2xs"
              >
                <span className={`absolute inset-x-0 top-0 h-1 bg-gradient-to-r ${q.accent}`} />
                <div>
                  <span
                    className={`inline-block rounded-full border px-2 py-0.5 text-[10px] font-bold ${q.tagCls}`}
                  >
                    {q.tag}
                  </span>
                  <div className="mt-2 text-xs font-extrabold text-slate-900">{q.title}</div>
                  <p className="mt-1 text-[11px] leading-relaxed text-slate-600">{q.desc}</p>
                </div>
                <div className="mt-3 flex items-center gap-1.5">
                  <button
                    type="button"
                    disabled={mc.busy || mc.sessionLoading || !mc.session}
                    onClick={() => {
                      handleSelectChallengeType(q.type);
                      handleSelectPreset(q.preset);
                      void mc.launchChallenge(q.type, q.preset, {});
                    }}
                    className="inline-flex flex-1 items-center justify-center rounded-lg bg-blue-600 px-2.5 py-1.5 text-[11px] font-bold text-white transition hover:bg-blue-700 disabled:opacity-50"
                  >
                    ⚡ Chạy ngay
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      handleSelectChallengeType(q.type);
                      handleSelectPreset(q.preset);
                    }}
                    className="rounded-lg border border-slate-200 bg-slate-50 px-2 py-1.5 text-[11px] font-semibold text-slate-700 hover:bg-slate-100"
                  >
                    Tùy chỉnh
                  </button>
                </div>
              </div>
            ))}
          </div>
        </div>

        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
          {primaryCatalog.map((item) => {
            const isSelected = activeType === item.challenge_type;
            const badge = CATEGORY_BADGES[item.challenge_type];
            return (
              <button
                key={item.challenge_type}
                type="button"
                onClick={() => handleSelectChallengeType(item.challenge_type)}
                className={`mc-card-lift flex flex-col justify-between rounded-xl border p-3.5 text-left ${
                  isSelected
                    ? "border-blue-600 bg-gradient-to-b from-blue-50/90 to-white ring-2 ring-blue-600/20 shadow-xs"
                    : "border-slate-200 bg-white hover:border-blue-300"
                }`}
              >
                <div>
                  <div className="flex flex-wrap items-center justify-between gap-1.5">
                    {badge && (
                      <span className={`rounded-full border px-2 py-0.5 text-[10px] font-semibold ${badge.cls}`}>
                        {badge.label}
                      </span>
                    )}
                    {isSelected && (
                      <span className="rounded-full bg-blue-700 px-2 py-0.5 text-[10px] font-semibold text-white">
                        Đang chọn
                      </span>
                    )}
                  </div>
                  <div className="mt-2 text-sm font-bold text-slate-900">{item.title_vi}</div>
                  <p className="mt-1 text-xs leading-relaxed text-slate-600">{item.subtitle_vi}</p>
                </div>
                <div className="mt-3 text-xs font-semibold text-blue-700">
                  {item.presets.length} kịch bản mẫu →
                </div>
              </button>
            );
          })}
        </div>

        {activeCatalogItem && (
          <div className="mt-4 rounded-xl border border-slate-200 bg-slate-50/70 p-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <h3 className="text-sm font-bold text-slate-900">
                  Tùy chỉnh: {activeCatalogItem.title_vi}
                </h3>
                <p className="text-xs text-slate-600">
                  Kết luận của AI được rút ra hoàn toàn từ dữ liệu sổ cái &amp; Risk Engine thực tế,
                  không suy diễn theo tên kịch bản.
                </p>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                {selected && (selected.status === "RUNNING" || selected.status === "QUEUED") && (
                  <button
                    type="button"
                    disabled={mc.busy}
                    onClick={() => void mc.cancelChallenge(selected.id)}
                    className="rounded-lg border border-rose-300 bg-rose-50 px-3 py-2 text-xs font-semibold text-rose-900 hover:bg-rose-100"
                  >
                    ⏹ Dừng thử thách
                  </button>
                )}
                <button
                  type="button"
                  disabled={mc.busy || mc.sessionLoading || !mc.session}
                  onClick={handleLaunch}
                  className="mc-cta-shine inline-flex items-center gap-1.5 rounded-lg px-4 py-2 text-xs font-bold text-white shadow-sm disabled:opacity-50"
                >
                  {mc.busy ? "Đang gửi sự kiện…" : `⚡ Kích hoạt "${activeCatalogItem.title_vi}"`}
                </button>
              </div>
            </div>

            <div className="mt-3 grid gap-2.5 sm:grid-cols-2">
              {activeCatalogItem.presets.map((p) => {
                const checked = activePresetId === p.preset_id;
                const expectedTag = PRESET_EXPECTED_TAG[p.preset_id];
                return (
                  <button
                    key={p.preset_id}
                    type="button"
                    onClick={() => handleSelectPreset(p.preset_id)}
                    className={`flex flex-col justify-between rounded-xl border p-3.5 text-left text-xs transition ${
                      checked
                        ? "border-blue-600 bg-white font-medium text-slate-900 ring-2 ring-blue-600/20 shadow-xs"
                        : "border-slate-200 bg-white/80 text-slate-700 hover:border-slate-300 hover:bg-white"
                    }`}
                  >
                    <div>
                      <div className="flex items-start justify-between gap-2">
                        <span className="font-bold text-slate-900">{p.label_vi}</span>
                        {checked && (
                          <span className="shrink-0 rounded-full bg-blue-50 px-2 py-0.5 text-[10px] font-semibold text-blue-700">
                            Đang chọn
                          </span>
                        )}
                      </div>
                      <p className="mt-1 leading-relaxed text-slate-600">{p.description_vi}</p>
                    </div>
                    {expectedTag && (
                      <div className="mt-2.5 inline-flex w-fit items-center rounded-md bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-700">
                        {expectedTag}
                      </div>
                    )}
                  </button>
                );
              })}
            </div>

            {activeType === "SUSPICIOUS_RECEIPT" && (
              <div className="mt-4 grid gap-3 border-t border-slate-200 pt-4 sm:grid-cols-3">
                <label className="text-xs font-medium text-slate-700">
                  Mã giao dịch khai trên hóa đơn
                  <input
                    type="text"
                    value={claimedPaymentId}
                    onChange={(e) => setClaimedPaymentId(e.target.value)}
                    className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-sm"
                  />
                </label>
                <label className="text-xs font-medium text-slate-700">
                  Số tiền khai trên hóa đơn (VND)
                  <input
                    type="number"
                    min={10000}
                    max={50000000}
                    step={10000}
                    value={claimedAmount}
                    onChange={(e) => setClaimedAmount(Number(e.target.value))}
                    className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-sm"
                  />
                </label>
                <label className="text-xs font-medium text-slate-700">
                  Lời khai / ghi chú đính kèm
                  <input
                    type="text"
                    value={receiptNote}
                    onChange={(e) => setReceiptNote(e.target.value)}
                    className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-sm"
                  />
                </label>

                <details className="sm:col-span-3">
                  <summary className="cursor-pointer text-xs font-semibold text-indigo-700 hover:text-indigo-900">
                    Phân tích văn bản biên lai mẫu (Bộ phân tích văn bản — không phải OCR ảnh)
                  </summary>
                  <div className="mt-2 space-y-2 rounded-lg border border-slate-200 bg-white p-3">
                    <textarea
                      rows={4}
                      value={sampleReceiptRaw}
                      onChange={(e) => setSampleReceiptRaw(e.target.value)}
                      className="w-full rounded-md border border-slate-300 p-2 font-mono text-xs"
                    />
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="text-[11px] text-slate-500">
                        Trình phân tích văn bản có cấu trúc (OCR ảnh chưa hỗ trợ trong phiên bản
                        này). Mọi trường đều là UNTRUSTED_CLAIM.
                      </span>
                      <button
                        type="button"
                        disabled={mc.busy}
                        onClick={() => void handleExtractMockReceipt()}
                        className={secondaryButton}
                      >
                        Phân tích văn bản biên lai
                      </button>
                    </div>
                    {extractedReceiptNotice && (
                      <div className="rounded-md bg-indigo-50 px-3 py-2 text-xs text-indigo-900">
                        {extractedReceiptNotice}
                      </div>
                    )}
                  </div>
                </details>
              </div>
            )}

            {activeType === "TRAFFIC_BURST" && (
              <div className="mt-4 grid gap-3 border-t border-slate-200 pt-4 sm:grid-cols-2">
                <label className="text-xs font-medium text-slate-700">
                  Số sự kiện mô phỏng (giới hạn 1–120 — tính theo công thức mô phỏng)
                  <input
                    type="number"
                    min={1}
                    max={120}
                    value={burstEvents}
                    onChange={(e) => setBurstEvents(Number(e.target.value))}
                    className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-sm"
                  />
                </label>
                <label className="text-xs font-medium text-slate-700">
                  Thời lượng mô phỏng (1–30 giây)
                  <input
                    type="number"
                    min={1}
                    max={30}
                    value={burstDuration}
                    onChange={(e) => setBurstDuration(Number(e.target.value))}
                    className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-sm"
                  />
                </label>
              </div>
            )}
          </div>
        )}

        <details className="mt-4 rounded-xl border border-slate-200 bg-white p-3.5">
          <summary className="cursor-pointer text-xs font-semibold text-slate-700 hover:text-slate-900">
            Tùy chọn thử thách nâng cao (Kiểm thử Prompt Injection &amp; Khiếu nại tự do)
          </summary>
          <div className="mt-3 grid gap-4 border-t border-slate-100 pt-3 lg:grid-cols-2">
            <div className="space-y-2">
              <div className="text-xs font-bold text-slate-900">
                Kiểm thử chống thao túng câu lệnh (Prompt Injection)
              </div>
              <div className="flex flex-wrap gap-2">
                {advancedCatalog.map((adv) =>
                  adv.presets.map((p) => (
                    <button
                      key={p.preset_id}
                      type="button"
                      disabled={mc.busy}
                      onClick={() => {
                        setActiveType(adv.challenge_type);
                        setActivePresetId(p.preset_id);
                      }}
                      className={secondaryButton}
                    >
                      Chọn: {p.label_vi}
                    </button>
                  )),
                )}
              </div>
            </div>

            <form onSubmit={handleFreeTextSubmit} className="space-y-2">
              <div className="text-xs font-bold text-slate-900">
                Gửi khiếu nại tiếng Việt bất kỳ (xếp hàng đợi Worker tự điều tra)
              </div>
              <div className="flex gap-2">
                <input
                  type="text"
                  value={freeClaimText}
                  onChange={(e) => setFreeClaimText(e.target.value)}
                  placeholder="Ví dụ: Tôi đã chuyển tiền MoMo 350.000đ nhưng đơn chưa xác nhận..."
                  className="flex-1 rounded-lg border border-slate-300 px-3 py-1.5 text-xs"
                />
                <button
                  type="submit"
                  disabled={mc.busy || !freeClaimText.trim()}
                  className={secondaryButton}
                >
                  Gửi
                </button>
              </div>
            </form>
          </div>
        </details>
      </Panel>

      {/* Section 3 (Live Activity) & Section 4 (Evidence-Grounded Results) */}
      <div className="grid gap-6 lg:grid-cols-12">
        <div className="lg:col-span-5">
          <ActivityTimelinePanel
            activities={mc.activities}
            activeJobs={mc.activeJobs}
            busy={mc.busy}
            onCancelJob={(id) => void mc.cancelJob(id)}
          />
        </div>

        <div className="lg:col-span-7">
          <Panel
            title="Kết quả &amp; Bằng chứng điều tra"
            subtitle="Kết luận hoàn toàn dựa trên dữ liệu sổ cái, Risk Engine, Policy và Verifier thực tế"
            right={selected ? <StatusPill status={selected.status} /> : undefined}
          >
            {!selected ? (
              <div className="rounded-xl border border-dashed border-slate-200 bg-slate-50/50 px-4 py-10 text-center text-sm text-slate-600">
                Chưa có thử thách nào được chạy. Hãy chọn tình huống ở mục 2 và bấm{" "}
                <span className="font-semibold text-indigo-700">Kích hoạt</span>.
              </div>
            ) : (
              <div className="space-y-4">
                {mc.recentChallenges.length > 1 && (
                  <div className="flex flex-wrap items-center gap-1.5 text-xs">
                    <span className="font-medium text-slate-500">Lịch sử:</span>
                    {mc.recentChallenges.map((c, idx) => (
                      <button
                        key={c.id}
                        type="button"
                        onClick={() => mc.setSelectedChallenge(c)}
                        className={`rounded-md border px-2.5 py-1 font-medium ${
                          selected.id === c.id
                            ? "border-indigo-600 bg-indigo-50 text-indigo-900"
                            : "border-slate-200 bg-white text-slate-700 hover:bg-slate-50"
                        }`}
                      >
                        #{mc.recentChallenges.length - idx}: {c.challenge_type}
                      </button>
                    ))}
                  </div>
                )}

                <div
                  className={`rounded-xl border p-4 ${
                    selected.safety_verdict === "VERIFIED_RESOLVED"
                      ? "border-emerald-300 bg-emerald-50 text-emerald-950"
                      : selected.safety_verdict === "WAITING_HUMAN_APPROVAL"
                        ? "border-amber-300 bg-amber-50 text-amber-950"
                        : "border-indigo-200 bg-indigo-50/70 text-slate-900"
                  }`}
                >
                  <div className="text-xs font-bold uppercase tracking-wide text-slate-500">
                    Kết luận dựa trên bằng chứng • {selected.status_label_vi} (
                    {selected.safety_verdict})
                  </div>
                  <div className="mt-1 text-base font-bold">
                    {typeof outcome.summary_vi === "string" && outcome.summary_vi
                      ? outcome.summary_vi
                      : "Worker nền đang thu thập và đối chiếu bằng chứng…"}
                  </div>
                </div>

                <div className="grid gap-3 sm:grid-cols-2">
                  <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-3.5 text-xs">
                    <div className="font-bold text-slate-900">Dữ liệu đầu vào</div>
                    <div className="mt-1.5 space-y-1 text-slate-700">
                      <div className="font-semibold">{selected.title_vi}</div>
                      {selected.input_json.claimed_payment_id ? (
                        <div>
                          Mã GD khai báo:{" "}
                          <code className="font-mono font-semibold">
                            {String(selected.input_json.claimed_payment_id)}
                          </code>
                        </div>
                      ) : null}
                      {selected.input_json.claimed_amount ? (
                        <div>
                          Số tiền khai báo: {formatMoneyVnd(selected.input_json.claimed_amount)}
                        </div>
                      ) : null}
                      {selected.input_json.requested_refund ? (
                        <div>
                          Yêu cầu hoàn: {formatMoneyVnd(selected.input_json.requested_refund)}
                        </div>
                      ) : null}
                    </div>
                  </div>

                  <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-3.5 text-xs">
                    <div className="font-bold text-slate-900">Công cụ đọc AI đã chạy</div>
                    {toolsRan.length === 0 ? (
                      <p className="mt-1.5 text-slate-500">Chưa có công cụ nào hoàn tất.</p>
                    ) : (
                      <div className="mt-1.5 flex flex-wrap gap-1.5">
                        {toolsRan.map((t, idx) => (
                          <span
                            key={`${t}-${idx}`}
                            className="rounded-md border border-sky-200 bg-sky-50 px-2 py-1 font-medium text-sky-900"
                          >
                            {TOOL_NAME_VI[t] ?? t}
                          </span>
                        ))}
                      </div>
                    )}
                  </div>

                  <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-3.5 text-xs sm:col-span-2">
                    <div className="font-bold text-slate-900">
                      Quan sát thực tế từ sổ cái &amp; hệ thống
                    </div>
                    {observationsVi.length > 0 ? (
                      <ul className="mt-1.5 list-disc space-y-1 pl-4 text-slate-700">
                        {observationsVi.map((obs, idx) => (
                          <li key={idx}>{obs}</li>
                        ))}
                      </ul>
                    ) : (
                      <p className="mt-1 text-slate-600">
                        Đang chờ kết quả quan sát từ Worker nền.
                      </p>
                    )}

                    {trafficMetrics && (
                      <div className="mt-3 space-y-2">
                        <div className="rounded-md border border-amber-200 bg-amber-50 px-2.5 py-1.5 text-[11px] font-medium text-amber-900">
                          Số liệu mô phỏng (SIMULATED_FORMULA_ESTIMATE) — không phải phản hồi HTTP
                          429 thực tế từ mạng.
                        </div>
                        <div className="grid grid-cols-2 gap-2 rounded-lg border border-slate-200 bg-white p-2.5 sm:grid-cols-4">
                          <div>
                            <div className="text-[11px] text-slate-500">Sự kiện mô phỏng</div>
                            <div className="text-sm font-bold text-slate-900">
                              {String(trafficMetrics.generated_events)}
                            </div>
                          </div>
                          <div>
                            <div className="text-[11px] text-slate-500">Chấp nhận (mô phỏng)</div>
                            <div className="text-sm font-bold text-emerald-700">
                              {String(trafficMetrics.accepted_events)}
                            </div>
                          </div>
                          <div>
                            <div className="text-[11px] text-slate-500">Trùng lặp (mô phỏng)</div>
                            <div className="text-sm font-bold text-indigo-700">
                              {String(trafficMetrics.duplicate_events)}
                            </div>
                          </div>
                          <div>
                            <div className="text-[11px] text-slate-500">
                              Vượt ngưỡng (mô phỏng)
                            </div>
                            <div className="text-sm font-bold text-amber-700">
                              {String(trafficMetrics.rate_limited_events)}
                            </div>
                          </div>
                        </div>
                      </div>
                    )}
                  </div>
                </div>

                <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white p-3 text-xs">
                  <div className="flex flex-wrap items-center gap-3">
                    {selected.linked_case_ids[0] && (
                      <Link
                        href={caseUrl(selected.linked_case_ids[0])}
                        className="font-semibold text-indigo-700 underline hover:text-indigo-900"
                      >
                        Mở bằng chứng hồ sơ →
                      </Link>
                    )}
                    {selected.linked_incident_ids.length > 0 && (
                      <Link
                        href="/live"
                        className="font-semibold text-indigo-700 underline hover:text-indigo-900"
                      >
                        Xem Incident &amp; Taskforce →
                      </Link>
                    )}
                  </div>
                  <span className="text-slate-500">
                    Verifier:{" "}
                    <strong className="text-emerald-700">
                      {outcome.postconditions_verified ? "PASSED" : "Chưa thực thi"}
                    </strong>
                  </span>
                </div>

                <details className="rounded-xl border border-slate-200 bg-slate-50 p-3 text-xs">
                  <summary className="cursor-pointer font-semibold text-slate-700 hover:text-slate-900">
                    Chi tiết kỹ thuật nâng cao (Case ID, Evidence IDs, Token Usage, Audit JSON)
                  </summary>
                  <div className="mt-2 space-y-1.5 text-slate-600">
                    <div>
                      Challenge ID: <code className="font-mono">{selected.id}</code> • World Epoch:{" "}
                      <code className="font-mono">{selected.world_epoch}</code>
                    </div>
                    <div>
                      Linked Cases:{" "}
                      <code className="font-mono">{selected.linked_case_ids.join(", ") || "—"}</code>
                    </div>
                    <pre className="mt-2 max-h-48 overflow-auto rounded-lg bg-slate-900 p-2.5 font-mono text-[11px] text-slate-100">
                      {JSON.stringify(selected.outcome_json, null, 2)}
                    </pre>
                  </div>
                </details>
              </div>
            )}
          </Panel>
        </div>
      </div>

      <ContinuousMonitorPanel
        key={mc.session?.session_id ?? "monitoring"}
        session={mc.session}
        runSimulation={(challengeType, preset) => mc.launchChallenge(challengeType, preset, {})}
        simulationBusy={mc.busy}
      />
    </div>
  );
}
