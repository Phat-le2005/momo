"use client";

import Link from "next/link";
import { useParams, useRouter, useSearchParams } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { EvidenceVisualizer } from "@/components/EvidenceVisualizer";
import { ApiError } from "@/lib/api";
import {
  getExperienceIncidentDetail,
  type ExperienceIncidentDetailResponse,
} from "@/lib/experience-api";
import {
  humanizeAnomalyRationale,
  labelAnomalyType,
  labelRecoveryCommand,
  labelSeverity,
  labelVerificationVerdict,
} from "@/lib/business-language";
import { useExperienceSession } from "@/providers/ExperienceSessionProvider";

type DetailTab = "overview" | "investigation" | "evidence" | "resolution" | "technical";

const TABS: ReadonlyArray<{ id: DetailTab; label: string }> = [
  { id: "overview", label: "Tổng quan" },
  { id: "investigation", label: "Điều tra" },
  { id: "evidence", label: "Bằng chứng" },
  { id: "resolution", label: "Xử lý & Kết quả" },
  { id: "technical", label: "Kỹ thuật" },
];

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

function executionBannerMessage(
  execState: string | undefined,
  monitoringOnline: boolean,
): { title: string; detail: string; cls: string } {
  switch ((execState || "").toUpperCase()) {
    case "INVESTIGATING":
      return {
        title: "Worker đang điều tra sự cố",
        detail: "Phiên điều tra đang chạy trên worker và đối chiếu dữ liệu thực tế từ cửa hàng.",
        cls: "border-[#BFDBFE] bg-[#EFF6FF] text-[#1E3A8A]",
      };
    case "RULE_BASED_CHECK":
      return {
        title: "Đang kiểm tra bằng quy tắc an toàn",
        detail: "Hệ thống đang chạy kiểm tra xác định theo bộ quy tắc nghiệp vụ.",
        cls: "border-[#BFDBFE] bg-[#EFF6FF] text-[#1E3A8A]",
      };
    case "QUEUED":
      return {
        title: "Sự cố đã được phát hiện và đang chờ điều tra",
        detail: "Hồ sơ đang nằm trong hàng đợi xử lý và chưa bắt đầu phiên suy luận AI.",
        cls: "border-[#FDE68A] bg-[#FFFBEB] text-[#92400E]",
      };
    case "BUDGET_EXHAUSTED":
      return {
        title: "Phân tích nâng cao đang tạm dừng do đạt giới hạn sử dụng",
        detail: monitoringOnline
          ? "Các cơ chế giám sát còn khả dụng sẽ tiếp tục theo dõi sự cố và dữ liệu cửa hàng."
          : "Ngân sách phiên đã đạt giới hạn an toàn. Bạn có thể kiểm tra bằng chứng để xử lý thủ công.",
        cls: "border-[#FDE68A] bg-[#FFFBEB] text-[#92400E]",
      };
    case "INTERRUPTED":
      return {
        title: "Quá trình điều tra chưa hoàn tất",
        detail: "Không có tiến trình điều tra nào đang chạy. Xem bằng chứng và hướng xử lý tiếp theo.",
        cls: "border-[#FECACA] bg-[#FEF2F2] text-[#991B1B]",
      };
    case "VERIFIED":
      return {
        title: "Đã kiểm chứng phục hồi",
        detail: "Bộ kiểm chứng độc lập đã đọc lại dữ liệu nguồn và xác nhận trạng thái đã ổn định.",
        cls: "border-[#A7F3D0] bg-[#ECFDF5] text-[#065F46]",
      };
    case "WAITING_APPROVAL":
      return {
        title: "Đang chờ người có quyền xác nhận",
        detail: "AI đã chuẩn bị phương án và đang chờ quản lý phê duyệt trước khi thực thi.",
        cls: "border-[#FDE68A] bg-[#FFFBEB] text-[#92400E]",
      };
    case "MANUAL_SUPPORT":
      return {
        title: "Cần nhân viên hỗ trợ trực tiếp",
        detail: "Hồ sơ cần chuyên viên kiểm tra đối chiếu để đảm bảo an toàn nghiệp vụ.",
        cls: "border-[#FECACA] bg-[#FEF2F2] text-[#991B1B]",
      };
    case "DETECTED":
      return {
        title: "Sự cố đã được ghi nhận",
        detail: "Chưa có trạng thái điều tra cho sự cố từ dữ liệu nguồn hiện tại.",
        cls: "border-[#E2E8F0] bg-[#F8FAFC] text-[#334155]",
      };
    case "PROVIDER_UNAVAILABLE":
      return {
        title: "Dịch vụ mô hình chưa khả dụng",
        detail: "Xem bằng chứng và trạng thái hồ sơ trước khi chọn hướng xử lý.",
        cls: "border-[#FDE68A] bg-[#FFFBEB] text-[#92400E]",
      };
    case "EXECUTING":
    case "VERIFYING":
      return {
        title: execState === "EXECUTING" ? "Đang thực thi lệnh xử lý" : "Đang kiểm chứng kết quả tại nguồn",
        detail: "Chờ bản ghi kiểm chứng hậu điều kiện để biết kết quả.",
        cls: "border-[#BFDBFE] bg-[#EFF6FF] text-[#1E3A8A]",
      };
    default:
      return {
        title: "Chưa xác định trạng thái điều tra",
        detail: "Nguồn chưa cung cấp trạng thái chi tiết. Mở hồ sơ Case nếu cần xem bản ghi điều phối.",
        cls: "border-[#E2E8F0] bg-[#F8FAFC] text-[#334155]",
      };
  }
}

export default function IncidentDetailPage() {
  const params = useParams<{ incidentId: string }>();
  const searchParams = useSearchParams();
  const router = useRouter();
  const { sessionToken, overview, envName } = useExperienceSession();

  const incidentId = decodeURIComponent(params?.incidentId ?? "");
  const tabParam = (searchParams.get("tab") ?? "overview") as DetailTab;
  const activeTab: DetailTab = TABS.some((t) => t.id === tabParam) ? tabParam : "overview";

  const [reloadNonce, setReloadNonce] = useState(0);
  const [fetchState, setFetchState] = useState<{
    key: string;
    data: ExperienceIncidentDetailResponse | null;
    error: string | null;
    notFound: boolean;
  }>({ key: "", data: null, error: null, notFound: false });
  const reqRef = useRef(0);

  const activeKey = incidentId && sessionToken ? `${incidentId}:${sessionToken}:${reloadNonce}` : "";

  useEffect(() => {
    if (!incidentId || !sessionToken || !activeKey) return;
    const reqId = ++reqRef.current;
    const controller = new AbortController();

    getExperienceIncidentDetail(sessionToken, incidentId, controller.signal)
      .then((res) => {
        if (reqRef.current !== reqId) return;
        setFetchState({ key: activeKey, data: res, error: null, notFound: false });
      })
      .catch((err: unknown) => {
        if (controller.signal.aborted || reqRef.current !== reqId) return;
        if (err instanceof ApiError && err.status === 404) {
          setFetchState({
            key: activeKey,
            data: null,
            notFound: true,
            error: "Không tìm thấy sự cố này trong phiên làm việc hiện tại.",
          });
        } else {
          setFetchState({
            key: activeKey,
            data: null,
            notFound: false,
            error: err instanceof Error ? err.message : "Không thể tải hồ sơ sự cố.",
          });
        }
      });

    return () => controller.abort();
  }, [incidentId, sessionToken, activeKey]);

  const isCurrent = fetchState.key === activeKey && activeKey !== "";
  const loading = Boolean(activeKey) && !isCurrent;
  const data = isCurrent ? fetchState.data : null;
  const errorMsg = isCurrent ? fetchState.error : null;
  const notFound = isCurrent ? fetchState.notFound : false;

  const setTab = (nextTab: DetailTab) => {
    router.replace(
      `/experience/incidents/${encodeURIComponent(incidentId)}?tab=${encodeURIComponent(nextTab)}`,
    );
  };

  const anom = data?.anomaly ?? null;
  const inc = data?.incident ?? null;
  const rec = inc?.recommended_action ?? null;
  const caseId = inc?.investigation.linked_case_id ?? anom?.linked_case_id;
  const monitoringOnline = overview?.guardian.connectivity_status === "CONNECTED";
  const execBanner = executionBannerMessage(inc?.execution_state, monitoringOnline);

  return (
    <div className="space-y-5">
      {/* Breadcrumb */}
      <nav aria-label="Breadcrumb" className="flex items-center gap-2 text-xs text-[#64748B]">
        <Link href="/experience/incidents" className="font-semibold text-[#2563EB] hover:underline">
          ← Quay lại Quản lý sự cố
        </Link>
        <span>/</span>
        <span className="truncate font-medium text-[#334155]">
          {inc?.title_vi ?? incidentId}
        </span>
      </nav>

      {!anom && <h1 className="fr-technical-page-heading">Hồ sơ sự cố</h1>}

      {loading && !data && (
        <div className="space-y-4" aria-busy="true">
          <div className="h-28 animate-pulse rounded-3xl bg-white" />
          <div className="h-64 animate-pulse rounded-3xl bg-white" />
        </div>
      )}

      {!loading && errorMsg && (
        <div
          role="alert"
          className="rounded-3xl border border-[#FECACA] bg-[#FEF2F2] p-6 text-sm text-[#991B1B]"
        >
          <p className="font-bold">
            {notFound ? "Không tìm thấy hồ sơ sự cố trong phiên này" : "Lỗi tải hồ sơ sự cố"}
          </p>
          <p className="mt-1 text-xs">{errorMsg}</p>
          <div className="mt-4 flex gap-2">
            {!notFound && (
              <button
                type="button"
                onClick={() => setReloadNonce((n) => n + 1)}
                className="rounded-xl bg-[#DC2626] px-4 py-2 text-xs font-semibold text-white"
              >
                Thử lại
              </button>
            )}
            <Link
              href="/experience/incidents"
              className="rounded-xl border border-[#FCA5A5] bg-white px-4 py-2 text-xs font-semibold text-[#991B1B]"
            >
              Về danh sách sự cố
            </Link>
          </div>
        </div>
      )}

      {anom && data && (
        <>
          {/* Sticky-style Executive Incident Header (NO big Case ID on primary actions) */}
          <section className="fr-panel fr-panel-pad">
            <div className="flex flex-wrap items-start justify-between gap-4">
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="rounded-full bg-[#EAF3FF] px-2.5 py-0.5 text-[11px] font-semibold text-[#1D4ED8]">
                    {inc?.category_label_vi ?? "Sự cố vận hành"}
                  </span>
                  <span className="rounded-full border border-[#E2E8F0] bg-[#F8FAFC] px-2.5 py-0.5 text-[11px] font-semibold text-[#334155]">
                    {inc?.severity_vi ?? labelSeverity(anom.severity)}
                  </span>
                  <span className="rounded-full border border-[#BFDBFE] bg-white px-2.5 py-0.5 text-[11px] font-semibold text-[#0B1739]">
                    {inc?.execution_state_vi ?? inc?.lifecycle_state_vi ?? "Chưa rõ trạng thái xử lý"}
                  </span>
                </div>
                <h1 className="fr-technical-page-heading mt-2 leading-snug">
                  {inc?.title_vi ?? labelAnomalyType(anom.anomaly_type)}
                </h1>
                <p className="mt-1 text-xs text-[#64748B]">
                  Phát hiện lúc {formatViDateTime(anom.first_observed_at)} · Cập nhật gần nhất{" "}
                  {formatViDateTime(anom.last_observed_at)}
                </p>
                <p className="mt-1 text-xs text-slate-600">{envName}</p>
                {inc && inc.affected_entities.length > 0 && (
                  <div className="mt-3 flex flex-wrap gap-2">
                    {inc.affected_entities.map((ent) => (
                      <span
                        key={`${ent.type}-${ent.id}`}
                        className="rounded-lg border border-[#E2E8F0] bg-[#F8FAFC] px-2.5 py-1 font-mono text-xs font-semibold text-[#0B1739]"
                      >
                        {ent.label_vi}
                      </span>
                    ))}
                  </div>
                )}
              </div>

              <div className="flex w-full min-w-0 flex-wrap gap-2 xl:w-auto">
                {caseId && <Link href={"/cases?" + new URLSearchParams({case: caseId, incident: incidentId})}
                  className="rounded-xl border border-[#E2E8F0] bg-white px-4 py-2 text-xs font-semibold text-[#334155] hover:bg-[#F8FAFC]">
                  Mở hồ sơ Case
                </Link>}
                {activeTab !== "investigation" && (
                  <button
                    type="button"
                    onClick={() => setTab("investigation")}
                    className="rounded-xl bg-[#2563EB] px-4 py-2 text-xs font-semibold text-white hover:bg-[#1D4ED8]"
                  >
                    Xem điều tra
                  </button>
                )}
                {activeTab !== "evidence" && (
                  <button
                    type="button"
                    onClick={() => setTab("evidence")}
                    className="rounded-xl border border-[#E2E8F0] bg-white px-4 py-2 text-xs font-semibold text-[#334155] hover:bg-[#F8FAFC]"
                  >
                    Xem bằng chứng
                  </button>
                )}
              </div>
            </div>

            {/* 5-Tab Bar */}
            <div
              role="tablist"
              aria-label="Các mục hồ sơ sự cố"
              className="fr-tabstrip mt-4"
            >
              {TABS.map((t) => (
                <button
                  key={t.id}
                  type="button"
                  role="tab"
                  aria-selected={activeTab === t.id}
                  tabIndex={activeTab === t.id ? 0 : -1}
                  onClick={() => setTab(t.id)}
                  onKeyDown={event => {
                    const index = TABS.findIndex(tab => tab.id === t.id);
                    const target = event.key === "Home" ? 0 : event.key === "End" ? TABS.length - 1
                      : event.key === "ArrowRight" ? (index + 1) % TABS.length
                      : event.key === "ArrowLeft" ? (index + TABS.length - 1) % TABS.length : -1;
                    if (target === -1) return;
                    event.preventDefault();
                    setTab(TABS[target].id);
                    event.currentTarget.parentElement?.querySelectorAll<HTMLButtonElement>('[role="tab"]')[target]?.focus();
                  }}
                >
                  {t.label}
                </button>
              ))}
            </div>
          </section>

          {/* TAB 1: TỔNG QUAN */}
          {activeTab === "overview" && (
            <div className="space-y-4">
              {rec && (
                <section className="rounded-2xl border border-[#BFDBFE] bg-[#EAF3FF]/60 p-5">
                  <p className="text-[11px] font-bold uppercase tracking-wider text-[#1D4ED8]">
                    Bước tiếp theo · {rec.actor_label_vi}
                  </p>
                  <p className="mt-1 text-sm font-bold text-[#0B1739]">{rec.action_vi}</p>
                  <p className="mt-1 text-xs text-[#334155]">{rec.reason_vi}</p>
                  {rec.requires_approval && <p className="mt-2 text-xs font-semibold">Cần phê duyệt trước khi thực hiện.</p>}
                  {rec.preconditions.length > 0 && <ul className="mt-2 list-disc space-y-1 pl-4 text-xs">
                    {rec.preconditions.map((condition) => <li key={condition}>{condition}</li>)}
                  </ul>}
                </section>
              )}

              <section className="fr-panel fr-panel-pad">
                <h3 className="text-sm font-bold text-[#0B1739]">Điều gì đang sai?</h3>
                <p className="mt-1 text-xs leading-relaxed text-[#475569]">
                  {inc?.summary_vi ?? humanizeAnomalyRationale(anom.rationale, anom.anomaly_type)}
                </p>
                <div className="mt-4">
                  <EvidenceVisualizer
                    evidenceViewType={inc?.evidence_view_type ?? "OPERATIONAL"}
                    observedFacts={inc?.observed_facts ?? []}
                    evidences={data.evidences}
                  />
                </div>
              </section>

              <div className="grid gap-4 md:grid-cols-2">
                <section className="fr-panel fr-panel-pad">
                  <h3 className="text-xs font-bold uppercase tracking-wider text-[#64748B]">
                    Mức độ ảnh hưởng
                  </h3>
                  <p className="mt-2 text-sm font-bold text-[#0B1739]">
                    {inc?.business_impact.status_vi ?? "Chưa đủ dữ liệu định lượng"}
                  </p>
                  <p className="mt-1 text-xs leading-relaxed text-[#475569]">
                    {inc?.business_impact.summary_vi}
                  </p>
                  {inc?.business_impact.status === "CONFIRMED" && (
                    <dl className="mt-3 grid gap-2 text-sm">
                      <div><dt>Đơn hàng đã ghi nhận</dt><dd>{inc.business_impact.affected_order_count ?? "—"}</dd></div>
                      <div><dt>Thanh toán đã ghi nhận</dt><dd>{inc.business_impact.affected_payment_count ?? "—"}</dd></div>
                      <div><dt>Giá trị giao dịch quan sát được</dt><dd>{inc.business_impact.observed_transaction_value_vnd == null
                        ? "—" : new Intl.NumberFormat("vi-VN", { style: "currency", currency: "VND" }).format(inc.business_impact.observed_transaction_value_vnd)}</dd></div>
                    </dl>
                  )}
                </section>

                <section className="fr-panel fr-panel-pad">
                  <h3 className="text-xs font-bold uppercase tracking-wider text-[#64748B]">
                    Nguyên nhân gốc
                  </h3>
                  <p className="mt-2 text-sm font-bold text-[#0B1739]">
                    {inc?.root_cause.status_vi ?? "Chưa xác minh nguyên nhân gốc"}
                  </p>
                  <p className="mt-1 text-xs leading-relaxed text-[#475569]">
                    {inc?.root_cause.note_vi}
                  </p>
                </section>
              </div>
            </div>
          )}

          {/* TAB 2: ĐIỀU TRA */}
          {activeTab === "investigation" && (
            <div className="space-y-4">
              <section className={`rounded-2xl border p-5 ${execBanner.cls}`}>
                <p className="text-sm font-bold">{execBanner.title}</p>
                <p className="mt-1 text-xs opacity-90">{execBanner.detail}</p>
                <p className="mt-2 text-xs">{envName}</p>
                {data.case && <p className="mt-1 text-xs">
                  Trạng thái Case · {data.case.state === "WAITING_EVIDENCE" ? "Chờ bổ sung bằng chứng" : data.case.state}
                </p>}
              </section>

              <section className="fr-panel fr-panel-pad">
                <h3 className="text-sm font-bold text-[#0B1739]">
                  Diễn biến điều tra thực tế ({data.timeline.length})
                </h3>
                {data.timeline.length === 0 ? (
                  <p className="mt-3 text-xs text-[#64748B]">
                    Chưa có bản ghi bước điều tra nào cho sự cố này.
                  </p>
                ) : (
                  <ol className="mt-4 space-y-3 border-l-2 border-[#DBEAFE] pl-4">
                    {data.timeline.map((ev) => (
                      <li key={ev.id} className="text-xs">
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <span className="font-bold text-[#0B1739]">{ev.label_vi}</span>
                          <span className="text-[11px] text-[#64748B]">
                            {formatViDateTime(ev.timestamp)}
                          </span>
                        </div>
                        {ev.detail_vi && <p className="mt-0.5 text-[#475569]">{ev.detail_vi}</p>}
                      </li>
                    ))}
                  </ol>
                )}
              </section>
            </div>
          )}

          {/* TAB 3: BẰNG CHỨNG */}
          {activeTab === "evidence" && (
            <div className="space-y-4">
              <section className="fr-panel fr-panel-pad">
                <h3 className="mb-3 text-sm font-bold text-[#0B1739]">
                  Dữ liệu đối chiếu xác thực
                </h3>
                <EvidenceVisualizer
                  evidenceViewType={inc?.evidence_view_type ?? "OPERATIONAL"}
                  observedFacts={inc?.observed_facts ?? []}
                  evidences={data.evidences}
                />
              </section>

              <section className="fr-panel fr-panel-pad">
                <h3 className="text-sm font-bold text-[#0B1739]">
                  Bản ghi bằng chứng từ hệ thống nguồn ({data.evidences.length})
                </h3>
                {data.evidences.length === 0 ? (
                  <p className="mt-2 text-xs text-[#64748B]">
                    Chưa có bản ghi bằng chứng rời trong hồ sơ điều tra.
                  </p>
                ) : (
                  <div className="mt-3 overflow-x-auto">
                    <table className="w-full text-left text-xs">
                      <thead>
                        <tr className="border-b border-[#E2E8F0] text-[10px] uppercase text-[#64748B]">
                          <th className="py-2 pr-3">Nguồn</th>
                          <th className="py-2 pr-3">Loại</th>
                          <th className="py-2 pr-3">Tham chiếu</th>
                          <th className="py-2 text-right">Thời điểm</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-[#F1F5F9]">
                        {data.evidences.map((ev) => (
                          <tr key={ev.id}>
                            <td className="py-2 pr-3 font-semibold text-[#0F172A]">{ev.source}</td>
                            <td className="py-2 pr-3 text-[#475569]">{ev.kind}</td>
                            <td className="break-all py-2 pr-3 font-mono text-[11px]">{ev.source_ref}</td>
                            <td className="py-2 text-right text-[#64748B]">
                              {formatViDateTime(ev.observed_at)}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </section>
            </div>
          )}

          {/* TAB 4: XỬ LÝ & KẾT QUẢ */}
          {activeTab === "resolution" && (
            <div className="space-y-4">
              <section className="fr-panel fr-panel-pad">
                <div className="flex items-center justify-between gap-2">
                  <h3 className="text-sm font-bold text-[#0B1739]">
                    Hành động khắc phục có kiểm soát ({data.recovery_commands.length})
                  </h3>
                  <span className="text-xs font-semibold text-[#334155]">
                    {inc?.verification.verdict_vi ??
                      labelVerificationVerdict(anom.verification_verdict)}
                  </span>
                </div>
                {data.recovery_commands.length === 0 ? (
                  <p className="mt-3 text-xs text-[#64748B]">
                    Chưa có hành động khắc phục được thực hiện cho lần xảy ra này.
                  </p>
                ) : (
                  <ul className="mt-3 space-y-2.5">
                    {data.recovery_commands.map((rc) => (
                      <li
                        key={rc.id}
                        className="rounded-2xl border border-[#E2E8F0] bg-[#F8FAFC] p-4 text-xs"
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <span className="font-bold text-[#0B1739]">
                            {rc.command_vi ?? labelRecoveryCommand(rc.command)}
                          </span>
                          <span className="rounded-full bg-white px-2.5 py-0.5 text-[11px] font-semibold ring-1 ring-[#E2E8F0]">
                            {rc.state_vi ?? rc.state}
                          </span>
                        </div>
                        <p className="mt-1 text-[#475569]">
                          <strong>Chính sách:</strong> {rc.policy_decision_vi ?? rc.policy_decision}{" "}
                          · <strong>Độ chắc chắn:</strong>{" "}
                          {rc.execution_certainty_vi ?? rc.execution_certainty}
                        </p>
                      </li>
                    ))}
                  </ul>
                )}
              </section>

              {inc?.before_after && inc.before_after.length > 0 && (
                <section className="rounded-3xl border border-[#A7F3D0] bg-[#ECFDF5]/60 p-5">
                  <h3 className="text-sm font-bold text-[#065F46]">
                    Đối chiếu trước &amp; sau xử lý (đã kiểm chứng)
                  </h3>
                  <div className="mt-3 overflow-hidden rounded-2xl border border-[#A7F3D0] bg-white">
                    <table className="w-full text-left text-xs">
                      <thead>
                        <tr className="border-b border-[#D1FAE5] bg-[#ECFDF5] text-[10px] font-bold uppercase text-[#065F46]">
                          <th className="px-4 py-2">Hạng mục</th>
                          <th className="px-4 py-2">Trước xử lý</th>
                          <th className="px-4 py-2">Sau xử lý</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-[#ECFDF5]">
                        {inc.before_after.map((row, idx) => (
                          <tr key={idx}>
                            <td className="px-4 py-2 font-semibold text-[#0F172A]">
                              {row.field_vi}
                            </td>
                            <td className="px-4 py-2 text-[#64748B]">{row.before_vi}</td>
                            <td className="px-4 py-2 font-semibold text-[#047857]">
                              {row.after_vi}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </section>
              )}
            </div>
          )}

          {/* TAB 5: KỸ THUẬT */}
          {activeTab === "technical" && (
            <section className="rounded-3xl border border-[#E2E8F0] bg-white p-5 text-xs shadow-xs">
              <h3 className="text-sm font-bold text-[#0B1739]">
                Thông tin kỹ thuật &amp; truy vết (dành cho kỹ sư &amp; ban giám khảo)
              </h3>
              <dl className="mt-3 grid gap-2 sm:grid-cols-2">
                <div>
                  <dt className="text-[#64748B]">Incident ID</dt>
                  <dd className="font-mono font-semibold">{anom.id}</dd>
                </div>
                <div>
                  <dt className="text-[#64748B]">Occurrence ID</dt>
                  <dd className="font-mono font-semibold">
                    {inc?.occurrence_id ?? anom.occurrence_count}
                  </dd>
                </div>
                <div>
                  <dt className="text-[#64748B]">Detector / Reason Code</dt>
                  <dd className="font-mono font-semibold">
                    {anom.detector_code} / {inc?.reason_code ?? anom.anomaly_type}
                  </dd>
                </div>
                <div>
                  <dt className="text-[#64748B]">Case ID (Legacy Case Center)</dt>
                  <dd className="font-mono font-semibold">
                    {caseId ?? "—"}
                  </dd>
                </div>
              </dl>
              <p className="mt-3 text-[#475569]">
                <strong>Raw Rationale:</strong> {anom.rationale || "—"}
              </p>
              {anom.evidence_refs.length > 0 && (
                <pre className="mt-3 max-h-64 overflow-auto rounded-2xl bg-[#0F172A] p-4 font-mono text-[11px] text-[#E2E8F0]">
                  {JSON.stringify(anom.evidence_refs, null, 2)}
                </pre>
              )}
            </section>
          )}
        </>
      )}
    </div>
  );
}
