"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { EvidenceVisualizer } from "@/components/EvidenceVisualizer";
import { PolicyDecisionTrace } from "@/components/PolicyDecisionTrace";
import {
  getExperienceIncidentDetail,
  type ExperienceIncidentDetailResponse,
} from "@/lib/experience-api";
import { ApiError } from "@/lib/api";
import {
  humanizeAnomalyRationale,
  labelAnomalyType,
  labelLifecycleState,
  labelRecoveryCommand,
  labelSeverity,
  labelVerificationVerdict,
} from "@/lib/business-language";

export interface IncidentDetailDrawerProps {
  anomalyId: string | null;
  sessionToken: string | null;
  onClose: () => void;
}

function formatViDateTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString("vi-VN", {
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    day: "2-digit",
    month: "2-digit",
  });
}

function severityChipCls(sev: string): string {
  switch (sev.toUpperCase()) {
    case "CRITICAL":
    case "HIGH":
      return "bg-[#FEF2F2] text-[#B91C1C] border-[#FECACA]";
    case "MEDIUM":
      return "bg-[#FFFBEB] text-[#B45309] border-[#FDE68A]";
    default:
      return "bg-[#EFF6FF] text-[#1D4ED8] border-[#BFDBFE]";
  }
}

/**
 * Incident Detail Experience 4.0 (Prompt 15.4 Section 14).
 *
 * Fetches `/api/v1/experience/incidents/{anomaly_id}` directly with AbortController &
 * stale-request guards, rendering structured Sections A-H directly from the backend
 * Business Incident Intelligence projection (zero English status leaks, zero guesswork).
 */
export function IncidentDetailDrawer({
  anomalyId,
  sessionToken,
  onClose,
}: IncidentDetailDrawerProps) {
  const [reloadNonce, setReloadNonce] = useState(0);
  const [fetchState, setFetchState] = useState<{
    key: string;
    data: ExperienceIncidentDetailResponse | null;
    errorMsg: string | null;
    notFound: boolean;
  }>({
    key: "",
    data: null,
    errorMsg: null,
    notFound: false,
  });
  const activeReqRef = useRef(0);

  const activeKey = anomalyId && sessionToken ? `${anomalyId}:${sessionToken}:${reloadNonce}` : "";

  const triggerRetry = useCallback(() => {
    setReloadNonce((n) => n + 1);
  }, []);

  useEffect(() => {
    if (!anomalyId) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [anomalyId, onClose]);

  useEffect(() => {
    if (!anomalyId || !sessionToken || !activeKey) return;

    const reqId = ++activeReqRef.current;
    const controller = new AbortController();

    getExperienceIncidentDetail(sessionToken, anomalyId, controller.signal)
      .then((res) => {
        if (activeReqRef.current !== reqId) return;
        setFetchState({ key: activeKey, data: res, errorMsg: null, notFound: false });
      })
      .catch((err: unknown) => {
        if (controller.signal.aborted || activeReqRef.current !== reqId) return;
        if (err instanceof ApiError && err.status === 404) {
          setFetchState({
            key: activeKey,
            data: null,
            notFound: true,
            errorMsg: "Không tìm thấy sự cố này trong phiên làm việc hiện tại.",
          });
        } else {
          setFetchState({
            key: activeKey,
            data: null,
            notFound: false,
            errorMsg:
              err instanceof Error
                ? err.message
                : "Không thể tải chi tiết sự cố lúc này. Vui lòng thử lại.",
          });
        }
      });

    return () => {
      controller.abort();
    };
  }, [anomalyId, sessionToken, activeKey]);

  if (!anomalyId) return null;

  const isCurrent = fetchState.key === activeKey && activeKey !== "";
  const loading = Boolean(activeKey) && !isCurrent;
  const data = isCurrent ? fetchState.data : null;
  const errorMsg = isCurrent ? fetchState.errorMsg : null;
  const notFound = isCurrent ? fetchState.notFound : false;

  const anom = data?.anomaly ?? null;
  const inc = data?.incident ?? null;
  const linkedCase = data?.case ?? null;
  const rec = inc?.recommended_action ?? null;

  return (
    <div
      className="fixed inset-0 z-[60] flex justify-end bg-slate-950/40 backdrop-blur-xs"
      role="dialog"
      aria-modal="true"
      aria-label="Hồ sơ sự cố chi tiết"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="flex h-full w-full max-w-2xl flex-col overflow-hidden bg-white shadow-2xl">
        {/* Sticky Section A — Summary Header */}
        <div className="flex items-start justify-between gap-3 border-b border-[#E2E8F0] bg-[#F8FAFC] px-6 py-4">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="rounded-full bg-[#EAF3FF] px-2.5 py-0.5 text-[11px] font-semibold text-[#1D4ED8]">
                {inc?.category_label_vi ?? "Hồ sơ sự cố"}
              </span>
              {anom && (
                <span
                  className={`rounded-full border px-2 py-0.5 text-[10px] font-semibold ${severityChipCls(
                    anom.severity,
                  )}`}
                >
                  {inc?.severity_vi ?? labelSeverity(anom.severity)}
                </span>
              )}
              {anom && (
                <span className="rounded-full border border-[#E2E8F0] bg-white px-2 py-0.5 text-[10px] font-semibold text-[#334155]">
                  {inc?.lifecycle_state_vi ?? labelLifecycleState(anom.lifecycle_state)}
                </span>
              )}
              {inc?.is_recurring && (
                <span className="rounded-full bg-[#FFFBEB] px-2 py-0.5 text-[10px] font-semibold text-[#B45309] ring-1 ring-[#FDE68A]">
                  Tái diễn ({inc.occurrence_count} lần)
                </span>
              )}
            </div>
            <h2 className="mt-2 text-lg font-bold leading-snug text-[#0B1739]">
              {inc?.title_vi ??
                (anom ? labelAnomalyType(anom.anomaly_type) : "Đang tải hồ sơ sự cố...")}
            </h2>
            {anom && (
              <p className="mt-0.5 text-xs text-[#64748B]">
                Phát hiện lúc {formatViDateTime(anom.first_observed_at)} · Cập nhật gần nhất{" "}
                {formatViDateTime(anom.last_observed_at)}
              </p>
            )}
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Đóng chi tiết sự cố"
            className="shrink-0 rounded-xl border border-[#E2E8F0] bg-white px-3 py-1.5 text-xs font-semibold text-[#475569] transition hover:bg-[#F1F5F9]"
          >
            Đóng (Esc)
          </button>
        </div>

        {/* Body */}
        <div className="flex-1 space-y-5 overflow-y-auto px-6 py-5">
          {loading && !data && (
            <div className="space-y-3" aria-busy="true">
              <div className="h-20 animate-pulse rounded-2xl bg-[#F1F5F9]" />
              <div className="h-32 animate-pulse rounded-2xl bg-[#F1F5F9]" />
              <div className="h-28 animate-pulse rounded-2xl bg-[#F1F5F9]" />
            </div>
          )}

          {!loading && errorMsg && (
            <div
              role="alert"
              className="rounded-2xl border border-[#FECACA] bg-[#FEF2F2] p-5 text-sm text-[#991B1B]"
            >
              <p className="font-bold">
                {notFound ? "Sự cố không tồn tại trong phiên này" : "Lỗi tải chi tiết sự cố"}
              </p>
              <p className="mt-1 text-xs leading-relaxed text-[#7F1D1D]">{errorMsg}</p>
              <div className="mt-3 flex flex-wrap gap-2">
                {!notFound && (
                  <button
                    type="button"
                    onClick={triggerRetry}
                    className="rounded-xl bg-[#DC2626] px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-[#B91C1C]"
                  >
                    Thử tải lại
                  </button>
                )}
                <button
                  type="button"
                  onClick={onClose}
                  className="rounded-xl border border-[#FCA5A5] bg-white px-3.5 py-1.5 text-xs font-semibold text-[#991B1B]"
                >
                  Đóng cửa sổ
                </button>
              </div>
            </div>
          )}

          {anom && data && (
            <>
              {/* Section F — Bạn cần làm gì lúc này? (Top Actionable Banner) */}
              {rec && (
                <section
                  aria-label="Hành động khuyến nghị"
                  className={`rounded-2xl border p-4 ${
                    rec.bucket === "COMPLETED"
                      ? "border-[#A7F3D0] bg-[#ECFDF5] text-[#065F46]"
                      : rec.bucket === "AI_HANDLING"
                        ? "border-[#BFDBFE] bg-[#EFF6FF] text-[#1E3A8A]"
                        : "border-[#FCD34D] bg-[#FFFBEB] text-[#92400E]"
                  }`}
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <p className="text-[11px] font-bold uppercase tracking-wider opacity-80">
                      Bạn cần làm gì lúc này? · {rec.actor_label_vi}
                    </p>
                    {rec.requires_approval && (
                      <span className="rounded-full bg-white/80 px-2 py-0.5 text-[10px] font-bold">
                        Cần phê duyệt
                      </span>
                    )}
                  </div>
                  <p className="mt-1 text-sm font-bold">{rec.action_vi}</p>
                  <p className="mt-1 text-xs opacity-90">{rec.reason_vi}</p>
                  {rec.preconditions.length > 0 && (
                    <ul className="mt-2 list-disc space-y-0.5 pl-4 text-[11px] opacity-90">
                      {rec.preconditions.map((pre, i) => (
                        <li key={i}>{pre}</li>
                      ))}
                    </ul>
                  )}
                  <div className="mt-3 flex flex-wrap gap-2">
                    <Link
                      href={`/experience/incidents/${encodeURIComponent(anom.id)}?tab=investigation`}
                      onClick={onClose}
                      className="inline-flex items-center gap-1.5 rounded-xl bg-[#0B1739] px-3.5 py-1.5 text-xs font-semibold text-white transition hover:bg-[#1E293B]"
                    >
                      Mở hồ sơ &amp; Xem điều tra →
                    </Link>
                  </div>
                </section>
              )}

              {/* Section A (Body) — Tóm tắt nghiệp vụ */}
              <section className="rounded-2xl border border-[#E2E8F0] bg-[#F8FAFC] p-4">
                <h3 className="text-xs font-bold uppercase tracking-wider text-[#64748B]">
                  A. Tóm tắt sự cố
                </h3>
                <p className="mt-1.5 text-sm leading-relaxed text-[#0F172A]">
                  {inc?.summary_vi ?? humanizeAnomalyRationale(anom.rationale, anom.anomaly_type)}
                </p>
                {inc && inc.affected_entities.length > 0 && (
                  <div className="mt-3 flex flex-wrap gap-2">
                    {inc.affected_entities.map((ent) => (
                      <span
                        key={`${ent.type}-${ent.id}`}
                        className="inline-flex items-center rounded-lg border border-[#E2E8F0] bg-white px-2.5 py-1 font-mono text-xs font-semibold text-[#0B1739]"
                      >
                        {ent.label_vi}
                      </span>
                    ))}
                  </div>
                )}
              </section>

              {/* Section B — Điều gì đang sai? (Structured Evidence Comparison) */}
              <section className="rounded-2xl border border-[#E2E8F0] bg-white p-4">
                <h3 className="mb-3 text-xs font-bold uppercase tracking-wider text-[#64748B]">
                  B. Điều gì đang sai? (Dữ liệu đối chiếu thực tế)
                </h3>
                <EvidenceVisualizer
                  evidenceViewType={inc?.evidence_view_type ?? "OPERATIONAL"}
                  observedFacts={inc?.observed_facts ?? []}
                  evidences={data.evidences}
                />
                {data.policy_trace && <PolicyDecisionTrace {...data.policy_trace}/>}
              </section>

              {/* Section C & D — Ảnh hưởng kinh doanh + Nguyên nhân */}
              <section className="grid gap-3 sm:grid-cols-2">
                <div className="rounded-2xl border border-[#E2E8F0] bg-white p-4">
                  <h3 className="text-xs font-bold uppercase tracking-wider text-[#64748B]">
                    C. Mức độ ảnh hưởng
                  </h3>
                  <p className="mt-1.5 text-xs font-bold text-[#0B1739]">
                    {inc?.business_impact.status_vi ?? "Chưa đủ dữ liệu định lượng"}
                  </p>
                  <p className="mt-1 text-xs leading-relaxed text-[#475569]">
                    {inc?.business_impact.summary_vi ??
                      "Đang thu thập thêm dữ liệu đối chiếu từ cửa hàng."}
                  </p>
                </div>

                <div className="rounded-2xl border border-[#E2E8F0] bg-white p-4">
                  <h3 className="text-xs font-bold uppercase tracking-wider text-[#64748B]">
                    D. Nguyên nhân gốc
                  </h3>
                  <p className="mt-1.5 text-xs font-bold text-[#0B1739]">
                    {inc?.root_cause.status_vi ?? "Chưa xác minh nguyên nhân gốc"}
                  </p>
                  <p className="mt-1 text-xs leading-relaxed text-[#475569]">
                    {inc?.root_cause.note_vi ??
                      "Hệ thống tách biệt rõ triệu chứng quan sát với nguyên nhân gốc chưa được chứng minh."}
                  </p>
                </div>
              </section>

              {/* Section G — Kết quả trước và sau (ONLY when verified on same occurrence) */}
              {inc?.before_after && inc.before_after.length > 0 && (
                <section className="rounded-2xl border border-[#A7F3D0] bg-[#ECFDF5]/60 p-4">
                  <h3 className="text-xs font-bold uppercase tracking-wider text-[#065F46]">
                    G. Kết quả đối chiếu trước &amp; sau xử lý (đã kiểm chứng)
                  </h3>
                  <div className="mt-2.5 overflow-hidden rounded-xl border border-[#A7F3D0] bg-white">
                    <table className="w-full text-left text-xs">
                      <thead>
                        <tr className="border-b border-[#D1FAE5] bg-[#ECFDF5] text-[10px] font-bold uppercase text-[#065F46]">
                          <th className="px-3 py-1.5">Hạng mục</th>
                          <th className="px-3 py-1.5">Trước xử lý</th>
                          <th className="px-3 py-1.5">Sau xử lý</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-[#ECFDF5]">
                        {inc.before_after.map((row, idx) => (
                          <tr key={idx}>
                            <td className="px-3 py-1.5 font-semibold text-[#0F172A]">
                              {row.field_vi}
                            </td>
                            <td className="px-3 py-1.5 text-[#64748B]">{row.before_vi}</td>
                            <td className="px-3 py-1.5 font-semibold text-[#047857]">
                              {row.after_vi}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </section>
              )}

              {/* Section E — AI Guardian đang làm gì / đã làm gì? */}
              <section className="rounded-2xl border border-[#E2E8F0] bg-white p-4">
                <div className="flex items-center justify-between gap-2">
                  <h3 className="text-xs font-bold uppercase tracking-wider text-[#64748B]">
                    E. Hành động kiểm soát của AI Guardian ({data.recovery_commands.length})
                  </h3>
                  <span className="text-[11px] font-semibold text-[#334155]">
                    {inc?.verification.verdict_vi ??
                      labelVerificationVerdict(anom.verification_verdict)}
                  </span>
                </div>
                {data.recovery_commands.length === 0 ? (
                  <p className="mt-2 text-xs text-[#64748B]">
                    Chưa có lệnh thay đổi trạng thái nào được thực thi cho lần xảy ra này.
                  </p>
                ) : (
                  <ul className="mt-2.5 space-y-2">
                    {data.recovery_commands.map((rc) => (
                      <li
                        key={rc.id}
                        className="rounded-xl border border-[#E2E8F0] bg-[#F8FAFC] p-3 text-xs"
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <span className="font-bold text-[#0B1739]">
                            {rc.command_vi ?? labelRecoveryCommand(rc.command)}
                          </span>
                          <span className="rounded-full bg-white px-2.5 py-0.5 text-[10px] font-semibold text-[#334155] ring-1 ring-[#E2E8F0]">
                            {rc.state_vi ?? rc.state}
                          </span>
                        </div>
                        <p className="mt-1 text-[11px] text-[#475569]">
                          <strong>Chính sách an toàn:</strong>{" "}
                          {rc.policy_decision_vi ?? rc.policy_decision} ·{" "}
                          <strong>Độ chắc chắn:</strong>{" "}
                          {rc.execution_certainty_vi ?? rc.execution_certainty}
                        </p>
                        <p className="mt-0.5 text-[10px] text-[#64748B]">
                          Cập nhật: {formatViDateTime(rc.updated_at)}
                          {rc.linkage_confidence === "CASE_FALLBACK" &&
                            " · (Liên kết qua hồ sơ chung — cần kiểm tra đúng lần xảy ra)"}
                        </p>
                      </li>
                    ))}
                  </ul>
                )}
              </section>

              {/* Section H — Timeline */}
              {data.timeline.length > 0 && (
                <section className="rounded-2xl border border-[#E2E8F0] bg-white p-4">
                  <h3 className="text-xs font-bold uppercase tracking-wider text-[#64748B]">
                    H. Nhật ký diễn biến ({data.timeline.length})
                  </h3>
                  <ol className="mt-2.5 space-y-2 border-l-2 border-[#E2E8F0] pl-3">
                    {data.timeline.slice(0, 12).map((ev) => (
                      <li key={ev.id} className="text-xs">
                        <div className="flex items-center justify-between gap-2">
                          <span className="font-semibold text-[#0F172A]">{ev.label_vi}</span>
                          <span className="shrink-0 text-[10px] text-[#64748B]">
                            {formatViDateTime(ev.timestamp)}
                          </span>
                        </div>
                        {ev.detail_vi && (
                          <p className="mt-0.5 text-[11px] text-[#475569]">{ev.detail_vi}</p>
                        )}
                      </li>
                    ))}
                  </ol>
                </section>
              )}

              {/* Collapsible Technical Details (for engineers & judges) */}
              <details className="rounded-2xl border border-[#E2E8F0] bg-[#F8FAFC] p-4">
                <summary className="cursor-pointer text-xs font-bold text-[#334155]">
                  Chi tiết kỹ thuật (dành cho kỹ sư &amp; ban giám khảo)
                </summary>
                <div className="mt-3 space-y-2 text-[11px] text-[#475569]">
                  <p>
                    <strong>Incident ID:</strong> <code className="font-mono">{anom.id}</code> ·{" "}
                    <strong>Occurrence:</strong>{" "}
                    <code className="font-mono">{inc?.occurrence_id ?? anom.occurrence_count}</code>{" "}
                    · <strong>Reason Code:</strong>{" "}
                    <code className="font-mono">{inc?.reason_code ?? anom.anomaly_type}</code>
                  </p>
                  <p>
                    <strong>Detector:</strong>{" "}
                    <code className="font-mono">{anom.detector_code}</code> ·{" "}
                    <strong>Merchant:</strong>{" "}
                    <code className="font-mono">{anom.merchant_id ?? "—"}</code> ·{" "}
                    <strong>World Epoch:</strong> {anom.world_epoch}
                  </p>
                  {linkedCase && (
                    <p>
                      <strong>Case ID:</strong> <code className="font-mono">{linkedCase.id}</code> (
                      {linkedCase.state}, v{linkedCase.version})
                    </p>
                  )}
                  <p>
                    <strong>Raw Rationale:</strong> {anom.rationale || "—"}
                  </p>
                  {anom.evidence_refs.length > 0 && (
                    <pre className="max-h-48 overflow-auto rounded-xl bg-[#0F172A] p-3 font-mono text-[10px] text-[#E2E8F0]">
                      {JSON.stringify(anom.evidence_refs, null, 2)}
                    </pre>
                  )}
                </div>
              </details>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
