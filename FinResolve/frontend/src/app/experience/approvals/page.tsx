"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { listExperienceIncidents, type ExperienceIncidentsListResponse } from "@/lib/experience-api";
import { useExperienceSession } from "@/providers/ExperienceSessionProvider";

const PAGE_SIZE = 20;
const workPath = "/experience/approvals";

export default function ExperienceApprovalsPage() {
  return <Suspense fallback={<p role="status">Đang mở hộp việc…</p>}><WorkInbox /></Suspense>;
}

function WorkInbox() {
  const state = useExperienceSession();
  return <WorkQueues key={JSON.stringify([state.sessionToken, state.worldEpoch])} state={state} />;
}

function WorkQueues({ state }: { state: ReturnType<typeof useExperienceSession> }) {
  const { sessionToken, worldEpoch, overview, bootstrap, isReadOnlyPreview, error, refreshNow, refreshSummaryNow } = state;
  const sessionId = bootstrap?.session.session_id;
  const params = useSearchParams();
  const requestedPage = Number(params.get("page") ?? "1");
  const page = Number.isSafeInteger(requestedPage) && requestedPage >= 1 && requestedPage <= 10000 ? requestedPage : 1;
  const selectedIncident = params.get("incident");
  const selectedProposal = params.get("proposal");
  const [result, setResult] = useState<ExperienceIncidentsListResponse | null>(null);
  const [failedPage, setFailedPage] = useState<number | null>(null);
  const [reload, setReload] = useState(0);

  useEffect(() => {
    if (!sessionToken || !sessionId) return;
    const controller = new AbortController();
    listExperienceIncidents(sessionToken, {
      page, page_size: PAGE_SIZE, status_filter: "NEEDS_USER", grouped: false,
    }, controller.signal).then((data) => {
      if (controller.signal.aborted) return;
      if (data.session_id !== sessionId || data.world_epoch !== worldEpoch) {
        setFailedPage(page);
        return;
      }
      setResult(data);
      setFailedPage(null);
    }).catch(() => { if (!controller.signal.aborted) setFailedPage(page); });
    return () => controller.abort();
  }, [sessionToken, sessionId, worldEpoch, page, reload]);

  const incidents = result?.page === page ? result : null;
  const incidentError = failedPage === page;
  const approvals = overview?.approvals ?? [];
  const proposal = approvals.find((item) => item.proposal_id === selectedProposal);
  const incident = incidents?.items.find((item) => item.incident_id === selectedIncident);
  const incidentHref = (pageNumber: number, incidentId?: string) => {
    const search = new URLSearchParams({ page: String(pageNumber) });
    if (incidentId) search.set("incident", incidentId);
    return `${workPath}?${search}#can-ho-tro`;
  };

  return (
    <div className="space-y-4">
      <nav className="fr-section-links" aria-label="Nguồn công việc">
        <a href="#cho-phe-duyet">Đề xuất phê duyệt</a>
        <a href="#can-ho-tro">Sự cố cần hỗ trợ</a>
        <Link href="/experience/business/caro?view=work">Công việc MiniStore</Link>
      </nav>
      {isReadOnlyPreview && <p className="fr-explainer">Phiên chỉ đọc. Bạn có thể xem hồ sơ và bằng chứng.</p>}
      <button type="button" className="fr-button" onClick={() => {
        void refreshNow();
        refreshSummaryNow();
        setReload((value) => value + 1);
      }}>Tải lại phê duyệt và sự cố</button>

      <section className="fr-panel fr-panel-pad" aria-labelledby="cho-phe-duyet">
        <h2 id="cho-phe-duyet" className="fr-section-heading">Đề xuất đang chờ bạn phê duyệt</h2>
        {approvals.length > 0 && <p className="fr-explainer">Đang hiển thị {approvals.length} đề xuất trong Tổng quan.</p>}
        {error && <p role="alert" className="mt-2 text-sm text-rose-700">
          Chưa đọc lại được đề xuất. {overview && "Đang hiển thị lần đọc trước."}
        </p>}
        {!overview && !error && <p role="status" className="fr-explainer">Đang tải đề xuất…</p>}
        {overview && !error && approvals.length === 0 && <p className="fr-explainer">Phiên này chưa có đề xuất chờ phê duyệt.</p>}
        {selectedProposal && (
          <div className="mt-3 rounded-lg border border-slate-200 p-3">
            {error || !proposal ? <p role="status">Hiện chưa xác nhận được đề xuất đã chọn trong phiên.</p> : (
              <>
                <p className="text-sm font-semibold">Xem bằng chứng và điều kiện xử lý trong hồ sơ.</p>
                <Link className="fr-button mt-2" href={`/cases?case=${encodeURIComponent(proposal.case_id)}`}>
                  {isReadOnlyPreview ? "Xem hồ sơ chỉ đọc →" : "Mở hồ sơ để xem xét phê duyệt →"}
                </Link>
                <details className="fr-explainer mt-2">
                  <summary>Chi tiết kỹ thuật</summary>
                  <p>{proposal.action_type} · {proposal.risk_level} · {proposal.status}</p>
                </details>
              </>
            )}
            <Link className="fr-button mt-2" href={`${workPath}#cho-phe-duyet`}>Bỏ chọn đề xuất</Link>
          </div>
        )}
        {approvals.length > 0 && <ul className="fr-inbox-list">
          {approvals.map((item) => (
            <li key={item.proposal_id}>
              <Link
                aria-current={item.proposal_id === selectedProposal ? "true" : undefined}
                className="fr-inbox-row"
                href={`${workPath}?${new URLSearchParams({ proposal: item.proposal_id })}#cho-phe-duyet`}
              >
                <span className="text-sm font-semibold">Xem đề xuất của hồ sơ {item.case_id}</span>
                <span className="text-xs font-semibold">Chờ phê duyệt</span>
              </Link>
            </li>
          ))}
        </ul>}
      </section>

      <section className="fr-panel fr-panel-pad" aria-labelledby="can-ho-tro">
        <h2 id="can-ho-tro" className="fr-section-heading">Sự cố cần quyết định hoặc hỗ trợ thủ công</h2>
        {incidents && <p className="fr-explainer">
          Trang {incidents.page} · Hiển thị {incidents.items.length} / {incidents.total} sự cố trong phiên ·{" "}
          {new Date(incidents.observed_at).toLocaleString("vi-VN")}
        </p>}
        {incidentError && <p role="alert" className="mt-2 text-sm text-rose-700">
          Chưa đọc được hàng đợi sự cố. {incidents && "Đang hiển thị lần đọc trước."}
        </p>}
        {incidents && !incidentError && (!incidents.source_available || incidents.freshness === "STALE") && (
          <p role="status" className="mt-2 text-sm text-amber-900">
            Nguồn chưa cập nhật. Các mục dưới đây lấy từ hồ sơ đã ghi nhận trong phiên.
          </p>
        )}
        {!incidents && !incidentError && <p role="status" className="fr-explainer">Đang tải sự cố…</p>}
        {incidents && !incidentError && incidents.items.length === 0 && <p className="fr-explainer">
          {incidents.total > 0 ? "Trang này không còn sự cố. Hãy quay lại trang trước."
            : incidents.source_available ? "Phiên này chưa có sự cố cần bạn xử lý." : "Chưa đủ dữ liệu nguồn để kết luận về hàng đợi."}
        </p>}
        {selectedIncident && (
          <div className="mt-3 rounded-lg border border-slate-200 p-3">
            {incidentError || !incident ? <p role="status">Hiện chưa xác nhận được sự cố đã chọn trên trang này.</p> : (
              <>
                <p className="text-sm font-semibold">{incident.title_vi}</p>
                <p className="fr-explainer mt-1">{incident.recommended_action.reason_vi}</p>
                <Link className="fr-button mt-2" href={`/experience/incidents/${encodeURIComponent(incident.incident_id)}`}>
                  Mở hồ sơ sự cố →
                </Link>
              </>
            )}
            <Link className="fr-button mt-2" href={incidentHref(page)}>Bỏ chọn sự cố</Link>
          </div>
        )}
        {incidents && <ul className="fr-inbox-list">
          {incidents.items.map((item) => (
            <li key={item.incident_id}>
              <Link href={incidentHref(page, item.incident_id)} className="fr-inbox-row"
                aria-current={item.incident_id === selectedIncident ? "true" : undefined}>
                <span className="min-w-0">
                  <strong className="block text-sm text-[#0B1739]">{item.title_vi}</strong>
                  <span className="fr-explainer mt-1 block">{item.recommended_action.action_vi}</span>
                  <span className="mt-1 block text-xs text-slate-600">
                    {item.affected_order_id && <>Đơn {item.affected_order_id} · </>}
                    <time dateTime={item.last_observed_at}>{new Date(item.last_observed_at).toLocaleString("vi-VN")}</time>
                  </span>
                </span>
                <span className="text-xs font-semibold">{item.execution_state_vi ?? item.lifecycle_state_vi}</span>
              </Link>
            </li>
          ))}
        </ul>}
        {(page > 1 || incidents?.has_more) && (
          <nav className="mt-3 flex flex-wrap gap-2" aria-label="Trang sự cố cần xử lý">
            {page > 1 && <Link href={incidentHref(page - 1)} className="fr-button">Trang trước</Link>}
            {incidents?.has_more && <Link href={incidentHref(page + 1)} className="fr-button">Trang sau</Link>}
          </nav>
        )}
      </section>

      <section className="fr-panel fr-panel-pad flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="fr-section-heading">Công việc MiniStore</h2>
          <p className="fr-explainer mt-1">{overview?.caro_available === false
            ? "Nguồn công việc MiniStore chưa khả dụng trong phiên này."
            : "Theo dõi và tiếp nhận công việc theo phạm vi của phiên."}</p>
        </div>
        <Link href="/experience/business/caro?view=work" className="fr-button">Mở hộp việc MiniStore</Link>
      </section>
    </div>
  );
}
