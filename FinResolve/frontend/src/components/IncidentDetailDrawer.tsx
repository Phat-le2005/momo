"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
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
  recommendUserAction,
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

/**
 * Standalone, independently-loaded Incident Detail Drawer (Prompt 15.3.1 P0 #2).
 *
 * Fetches `/api/v1/experience/incidents/{anomaly_id}` directly with AbortController and
 * stale-request guards, so opening ANY historical, recovered, or escalated incident
 * always renders complete, session-scoped truth regardless of `/overview` pagination.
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
  const linkedCase = data?.case ?? null;
  const hasPendingApproval = (data?.approvals ?? []).some((a) => a.status === "PROPOSED");
  const actionAdvice = anom
    ? recommendUserAction(anom.lifecycle_state, anom.verification_verdict, hasPendingApproval)
    : null;

  return (
    <div
      className="fixed inset-0 z-[60] flex justify-end bg-slate-950/35 backdrop-blur-xs"
      role="dialog"
      aria-modal="true"
      aria-label="Chi tiết sự cố vận hành"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="flex h-full w-full max-w-xl flex-col overflow-hidden bg-white shadow-2xl">
        {/* Sticky Drawer Header */}
        <div className="flex items-start justify-between gap-3 border-b border-[#E2E8F0] bg-[#F8FAFC] px-6 py-4">
          <div className="min-w-0">
            <span className="inline-flex items-center gap-1.5 rounded-full bg-[#EFF6FF] px-2.5 py-0.5 text-[11px] font-semibold text-[#1D4ED8]">
              Hồ sơ sự cố trực tiếp
            </span>
            <h2 className="mt-1.5 truncate text-lg font-bold text-[#0B1739]">
              {anom ? labelAnomalyType(anom.anomaly_type) : "Đang tải chi tiết sự cố..."}
            </h2>
            {anom && (
              <p className="mt-0.5 text-xs text-[#64748B]">
                Phát hiện lúc {formatViDateTime(anom.first_observed_at)} · Mức độ:{" "}
                <strong className="text-[#0F172A]">{labelSeverity(anom.severity)}</strong>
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

        {/* Drawer Body */}
        <div className="flex-1 space-y-5 overflow-y-auto px-6 py-5">
          {loading && !data && (
            <div className="space-y-3" aria-busy="true">
              <div className="h-20 animate-pulse rounded-2xl bg-[#F1F5F9]" />
              <div className="h-28 animate-pulse rounded-2xl bg-[#F1F5F9]" />
              <div className="h-36 animate-pulse rounded-2xl bg-[#F1F5F9]" />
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
              {/* Q6: Bạn cần làm gì lúc này? (Top Action Banner) */}
              {actionAdvice && (
                <div
                  className={`rounded-2xl border p-4 ${
                    actionAdvice.tone === "urgent"
                      ? "border-[#FCD34D] bg-[#FFFBEB] text-[#92400E]"
                      : actionAdvice.tone === "success"
                        ? "border-[#A7F3D0] bg-[#ECFDF5] text-[#065F46]"
                        : "border-[#BFDBFE] bg-[#EFF6FF] text-[#1E3A8A]"
                  }`}
                >
                  <p className="text-[11px] font-bold uppercase tracking-wider opacity-80">
                    Bạn cần làm gì lúc này?
                  </p>
                  <p className="mt-1 text-sm font-bold">{actionAdvice.title}</p>
                  {anom.linked_case_id && (
                    <div className="mt-3 flex flex-wrap items-center gap-2">
                      <Link
                        href={`/cases?case=${encodeURIComponent(anom.linked_case_id)}`}
                        className="inline-flex items-center gap-1.5 rounded-xl bg-[#0B1739] px-3.5 py-1.5 text-xs font-semibold text-white transition hover:bg-[#1E293B]"
                      >
                        Mở hồ sơ điều tra ({anom.linked_case_id}) →
                      </Link>
                    </div>
                  )}
                </div>
              )}

              {/* Q1: Chuyện gì đang xảy ra? */}
              <section className="rounded-2xl border border-[#E2E8F0] bg-[#F8FAFC] p-4">
                <h3 className="text-xs font-bold uppercase tracking-wider text-[#64748B]">
                  1. Chuyện gì đang xảy ra?
                </h3>
                <p className="mt-1.5 text-sm leading-relaxed text-[#0F172A]">
                  {humanizeAnomalyRationale(anom.rationale, anom.anomaly_type)}
                </p>
              </section>

              {/* Q2 + Q5: Ảnh hưởng & Trạng thái phục hồi */}
              <section className="grid gap-3 sm:grid-cols-2">
                <div className="rounded-2xl border border-[#E2E8F0] bg-white p-4">
                  <h3 className="text-xs font-bold uppercase tracking-wider text-[#64748B]">
                    2. Đối tượng bị ảnh hưởng
                  </h3>
                  <dl className="mt-2 space-y-1.5 text-xs">
                    <div className="flex items-center justify-between gap-2">
                      <dt className="text-[#64748B]">Mã đơn hàng</dt>
                      <dd className="font-mono font-semibold text-[#0F172A]">
                        {anom.affected_order_id ?? "Không gắn đơn cụ thể"}
                      </dd>
                    </div>
                    <div className="flex items-center justify-between gap-2">
                      <dt className="text-[#64748B]">Mã thanh toán</dt>
                      <dd className="font-mono font-semibold text-[#0F172A]">
                        {anom.affected_payment_id ?? "Không có"}
                      </dd>
                    </div>
                    <div className="flex items-center justify-between gap-2">
                      <dt className="text-[#64748B]">Số lần ghi nhận</dt>
                      <dd className="font-semibold text-[#0F172A]">{anom.occurrence_count} lần</dd>
                    </div>
                  </dl>
                </div>

                <div className="rounded-2xl border border-[#E2E8F0] bg-white p-4">
                  <h3 className="text-xs font-bold uppercase tracking-wider text-[#64748B]">
                    3. Trạng thái phục hồi
                  </h3>
                  <dl className="mt-2 space-y-1.5 text-xs">
                    <div className="flex items-center justify-between gap-2">
                      <dt className="text-[#64748B]">Trạng thái</dt>
                      <dd className="font-semibold text-[#0F172A]">
                        {labelLifecycleState(anom.lifecycle_state)}
                      </dd>
                    </div>
                    <div className="flex items-center justify-between gap-2">
                      <dt className="text-[#64748B]">Kiểm chứng</dt>
                      <dd className="font-semibold text-[#0F172A]">
                        {labelVerificationVerdict(anom.verification_verdict)}
                      </dd>
                    </div>
                    <div className="flex items-center justify-between gap-2">
                      <dt className="text-[#64748B]">Thời điểm phục hồi</dt>
                      <dd className="font-semibold text-[#0F172A]">
                        {formatViDateTime(anom.verified_recovered_at)}
                      </dd>
                    </div>
                  </dl>
                </div>
              </section>

              {/* Q4: AI Guardian đã làm gì? (Strictly linked recovery commands) */}
              <section className="rounded-2xl border border-[#E2E8F0] bg-white p-4">
                <h3 className="text-xs font-bold uppercase tracking-wider text-[#64748B]">
                  4. Hành động khắc phục của AI Guardian ({data.recovery_commands.length})
                </h3>
                {data.recovery_commands.length === 0 ? (
                  <p className="mt-2 text-xs text-[#64748B]">
                    Chưa có lệnh phục hồi nào được gửi cho sự cố này (AI đang quan sát hoặc chờ đủ
                    bằng chứng xác thực).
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
                            {labelRecoveryCommand(rc.command)}
                          </span>
                          <span className="rounded-full bg-white px-2 py-0.5 text-[10px] font-semibold text-[#334155] ring-1 ring-[#E2E8F0]">
                            {rc.state}
                          </span>
                        </div>
                        <p className="mt-1 text-[11px] text-[#64748B]">
                          Quyết định chính sách: <strong>{rc.policy_decision}</strong> · Độ chắc
                          chắn thực thi: <strong>{rc.execution_certainty}</strong> ·{" "}
                          {formatViDateTime(rc.updated_at)}
                        </p>
                      </li>
                    ))}
                  </ul>
                )}
              </section>

              {/* Q3: Bằng chứng hệ thống đã đối chiếu */}
              <section className="rounded-2xl border border-[#E2E8F0] bg-white p-4">
                <h3 className="text-xs font-bold uppercase tracking-wider text-[#64748B]">
                  5. Bằng chứng xác thực đã thu thập ({data.evidences.length})
                </h3>
                {data.evidences.length === 0 ? (
                  <p className="mt-2 text-xs text-[#64748B]">
                    Chưa có bản ghi bằng chứng rời trong hồ sơ (xem chi tiết quan sát ở mục kỹ thuật
                    bên dưới).
                  </p>
                ) : (
                  <div className="mt-2.5 overflow-x-auto">
                    <table className="w-full text-left text-xs">
                      <thead>
                        <tr className="border-b border-[#E2E8F0] text-[10px] uppercase text-[#64748B]">
                          <th className="py-1.5 pr-2">Nguồn</th>
                          <th className="py-1.5 pr-2">Loại</th>
                          <th className="py-1.5 pr-2">Tham chiếu</th>
                          <th className="py-1.5 text-right">Thời điểm</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-[#F1F5F9]">
                        {data.evidences.map((ev) => (
                          <tr key={ev.id}>
                            <td className="py-1.5 pr-2 font-semibold text-[#0F172A]">{ev.source}</td>
                            <td className="py-1.5 pr-2 text-[#475569]">{ev.kind}</td>
                            <td className="py-1.5 pr-2 font-mono text-[11px] text-[#334155]">
                              {ev.source_ref}
                            </td>
                            <td className="py-1.5 text-right text-[#64748B]">
                              {formatViDateTime(ev.observed_at)}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </section>

              {/* Chronological Timeline */}
              {data.timeline.length > 0 && (
                <section className="rounded-2xl border border-[#E2E8F0] bg-white p-4">
                  <h3 className="text-xs font-bold uppercase tracking-wider text-[#64748B]">
                    6. Nhật ký diễn biến ({data.timeline.length})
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
                    <strong>Anomaly ID:</strong> <code className="font-mono">{anom.id}</code> ·{" "}
                    <strong>Detector:</strong>{" "}
                    <code className="font-mono">{anom.detector_code}</code> ·{" "}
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
