"use client";

import { useEffect, useRef, useState } from "react";
import {
  listExperienceIncidents,
  type BusinessIncidentGroup,
  type ExperienceIncidentsListResponse,
} from "@/lib/experience-api";

export interface IncidentManagementWorkspaceProps {
  sessionToken: string | null;
  worldEpoch: number;
  onSelectIncidentId: (incidentId: string) => void;
  refreshTick?: number;
}

type StatusQuickFilter =
  | "ACTIVE"
  | "NEEDS_USER"
  | "AI_HANDLING"
  | "MONITORING"
  | "RECOVERED"
  | "NEEDS_SUPPORT"
  | "ALL";

const QUICK_FILTERS: ReadonlyArray<{ id: StatusQuickFilter; label: string }> = [
  { id: "ACTIVE", label: "Đang hoạt động" },
  { id: "NEEDS_USER", label: "Cần tôi xử lý" },
  { id: "AI_HANDLING", label: "AI đang xử lý" },
  { id: "MONITORING", label: "Đang theo dõi" },
  { id: "RECOVERED", label: "Đã kiểm chứng phục hồi" },
  { id: "NEEDS_SUPPORT", label: "Cần hỗ trợ" },
  { id: "ALL", label: "Tất cả" },
];

const CATEGORY_OPTIONS: ReadonlyArray<{ id: string; label: string }> = [
  { id: "ALL", label: "Tất cả nhóm nghiệp vụ" },
  { id: "PAYMENT", label: "Thanh toán" },
  { id: "ORDER", label: "Đơn hàng" },
  { id: "REFUND", label: "Hoàn tiền" },
  { id: "INVENTORY", label: "Tồn kho" },
  { id: "SYNC", label: "Đồng bộ dữ liệu" },
  { id: "RECEIPT", label: "Đối chiếu biên lai" },
  { id: "OPERATIONS", label: "Vận hành hệ thống" },
];

function formatShortTime(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString("vi-VN", {
    hour: "2-digit",
    minute: "2-digit",
    day: "2-digit",
    month: "2-digit",
  });
}

function severityCls(sev: string): string {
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

function lifecycleCls(state: string): string {
  switch (state.toUpperCase()) {
    case "RECOVERED":
      return "bg-[#ECFDF5] text-[#047857] border-[#A7F3D0]";
    case "PARTIALLY_RESOLVED":
    case "ESCALATED":
      return "bg-[#FFFBEB] text-[#B45309] border-[#FDE68A]";
    case "INVESTIGATING":
    case "RECOVERY_PENDING":
      return "bg-[#EFF6FF] text-[#1D4ED8] border-[#BFDBFE]";
    default:
      return "bg-[#F8FAFC] text-[#475569] border-[#E2E8F0]";
  }
}

/**
 * Professional Incident Management Workspace (Prompt 15.4 Section 13).
 * Server-side paginated, searchable, filterable & evidence-grouped incident table.
 */
export function IncidentManagementWorkspace({
  sessionToken,
  worldEpoch,
  onSelectIncidentId,
  refreshTick = 0,
}: IncidentManagementWorkspaceProps) {
  const [statusFilter, setStatusFilter] = useState<StatusQuickFilter>("ACTIVE");
  const [category, setCategory] = useState<string>("ALL");
  const [searchInput, setSearchInput] = useState("");
  const [grouped, setGrouped] = useState(true);
  const [page, setPage] = useState(1);
  const [expandedGroups, setExpandedGroups] = useState<Record<string, boolean>>({});
  const [fetchState, setFetchState] = useState<{
    key: string;
    data: ExperienceIncidentsListResponse | null;
    error: string | null;
  }>({ key: "", data: null, error: null });
  const reqIdRef = useRef(0);

  const activeKey = sessionToken
    ? `${sessionToken}:${worldEpoch}:${statusFilter}:${category}:${searchInput.trim()}:${grouped}:${page}:${refreshTick}`
    : "";

  useEffect(() => {
    if (!sessionToken || !activeKey) return;
    const reqId = ++reqIdRef.current;
    const controller = new AbortController();

    listExperienceIncidents(
      sessionToken,
      {
        page,
        page_size: 15,
        search: searchInput.trim() || undefined,
        category: category !== "ALL" ? category : undefined,
        status_filter: statusFilter !== "ALL" ? statusFilter : undefined,
        grouped,
        sort_by: "priority",
      },
      controller.signal,
    )
      .then((res) => {
        if (reqIdRef.current !== reqId) return;
        setFetchState({ key: activeKey, data: res, error: null });
      })
      .catch((err: unknown) => {
        if (controller.signal.aborted || reqIdRef.current !== reqId) return;
        setFetchState((prev) => ({
          key: activeKey,
          data: prev.data,
          error: err instanceof Error ? err.message : "Không thể tải danh sách sự cố.",
        }));
      });

    return () => controller.abort();
  }, [sessionToken, activeKey, page, searchInput, category, statusFilter, grouped]);

  const isCurrent = fetchState.key === activeKey && activeKey !== "";
  const loading = Boolean(activeKey) && !isCurrent;
  const data = activeKey ? fetchState.data : null;
  const errorMsg = isCurrent ? fetchState.error : null;

  const groups: BusinessIncidentGroup[] = data
    ? grouped
      ? data.groups
      : data.items.map((item) => ({
          group_id: `SINGLE-${item.incident_id}`,
          relationship_type: "SINGLE_INCIDENT",
          is_grouped: false,
          category: item.category,
          category_label_vi: item.category_label_vi,
          reason_code: item.reason_code,
          title_vi: item.title_vi,
          summary_vi: item.summary_vi,
          severity: item.severity,
          severity_vi: item.severity_vi,
          lifecycle_state: item.lifecycle_state,
          lifecycle_state_vi: item.lifecycle_state_vi,
          total_alerts: 1,
          active_alerts: item.lifecycle_state === "RECOVERED" ? 0 : 1,
          recovered_alerts: item.lifecycle_state === "RECOVERED" ? 1 : 0,
          lead_incident_id: item.incident_id,
          recommended_action: item.recommended_action,
          first_observed_at: item.first_observed_at,
          last_observed_at: item.last_observed_at,
          members: [item],
        }))
    : [];

  return (
    <section
      aria-label="Quản lý sự cố chuyên nghiệp"
      className="rounded-3xl border border-[#DBEAFE] bg-white p-5 shadow-xs"
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-lg font-bold text-[#0B1739]">Quản lý sự cố vận hành</h2>
          <p className="mt-0.5 text-xs text-[#64748B]">
            Tìm kiếm, lọc và phân trang trực tiếp trên dữ liệu sự cố đã phân loại nghiệp vụ.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-xl border border-[#E2E8F0] bg-[#F8FAFC] px-3 py-1.5 font-medium text-[#334155]">
            <input
              type="checkbox"
              checked={grouped}
              onChange={(e) => {
                setGrouped(e.target.checked);
                setPage(1);
              }}
              className="rounded border-[#CBD5E1] text-[#2563EB]"
            />
            Gom nhóm cảnh báo liên quan
          </label>
        </div>
      </div>

      {/* Quick Filter Pills */}
      <div className="mt-4 flex flex-wrap items-center gap-1.5" role="group" aria-label="Bộ lọc nhanh trạng thái">
        {QUICK_FILTERS.map((f) => {
          const cnt =
            f.id === "ALL"
              ? data?.summary_counts.all
              : f.id === "NEEDS_USER"
                ? data?.summary_counts.needs_user
                : f.id === "AI_HANDLING"
                  ? data?.summary_counts.ai_handling
                  : f.id === "MONITORING"
                    ? data?.summary_counts.monitoring
                    : f.id === "RECOVERED"
                      ? data?.summary_counts.recovered
                      : f.id === "NEEDS_SUPPORT"
                        ? data?.summary_counts.needs_support
                        : undefined;
          return (
            <button
              key={f.id}
              type="button"
              onClick={() => {
                setStatusFilter(f.id);
                setPage(1);
              }}
              aria-pressed={statusFilter === f.id}
              className={`rounded-full px-3 py-1 text-xs font-semibold transition ${
                statusFilter === f.id
                  ? "bg-[#2563EB] text-white"
                  : "border border-[#E2E8F0] bg-[#F8FAFC] text-[#475569] hover:border-[#BFDBFE] hover:text-[#0B1739]"
              }`}
            >
              {f.label}
              {typeof cnt === "number" ? ` (${cnt})` : ""}
            </button>
          );
        })}
      </div>

      {/* Search & Category Controls */}
      <div className="mt-3 flex flex-col gap-2.5 sm:flex-row sm:items-center sm:justify-between">
        <div className="flex flex-1 flex-wrap items-center gap-2">
          <input
            type="search"
            value={searchInput}
            onChange={(e) => {
              setSearchInput(e.target.value);
              setPage(1);
            }}
            placeholder="Tìm theo tên sự cố, mã đơn hàng, mã giao dịch, mã hồ sơ..."
            aria-label="Tìm kiếm sự cố trên máy chủ"
            className="w-full max-w-md rounded-xl border border-[#E2E8F0] bg-[#F8FAFC] px-3.5 py-2 text-xs text-[#0F172A] placeholder:text-[#94A3B8] focus:border-[#2563EB] focus:bg-white focus:outline-none"
          />
          <select
            value={category}
            onChange={(e) => {
              setCategory(e.target.value);
              setPage(1);
            }}
            aria-label="Lọc theo nhóm nghiệp vụ"
            className="rounded-xl border border-[#E2E8F0] bg-[#F8FAFC] px-3 py-2 text-xs font-medium text-[#334155] focus:border-[#2563EB] focus:bg-white focus:outline-none"
          >
            {CATEGORY_OPTIONS.map((opt) => (
              <option key={opt.id} value={opt.id}>
                {opt.label}
              </option>
            ))}
          </select>
        </div>
        <span className="text-xs text-[#64748B]">
          {loading ? "Đang tải..." : `Hiển thị ${groups.length} / ${data?.total ?? 0} sự cố`}
        </span>
      </div>

      {errorMsg && (
        <div role="alert" className="mt-3 rounded-xl border border-[#FECACA] bg-[#FEF2F2] px-4 py-2.5 text-xs text-[#991B1B]">
          {errorMsg}
        </div>
      )}

      {/* Professional Operations Table */}
      <div className="mt-4 overflow-x-auto rounded-2xl border border-[#E2E8F0]">
        <table className="w-full min-w-[760px] text-left text-xs">
          <thead>
            <tr className="border-b border-[#E2E8F0] bg-[#F8FAFC] text-[10px] font-bold uppercase tracking-wider text-[#64748B]">
              <th className="px-4 py-3">Sự cố</th>
              <th className="px-3 py-3">Nhóm</th>
              <th className="px-3 py-3">Mức độ</th>
              <th className="px-3 py-3">Trạng thái</th>
              <th className="px-3 py-3">Việc tiếp theo</th>
              <th className="px-3 py-3 text-right">Cập nhật</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-[#F1F5F9] bg-white">
            {groups.length === 0 ? (
              <tr>
                <td colSpan={6} className="px-4 py-8 text-center text-xs text-[#64748B]">
                  {loading
                    ? "Đang tải danh sách sự cố từ máy chủ..."
                    : "Không có sự cố nào phù hợp với bộ lọc hiện tại."}
                </td>
              </tr>
            ) : (
              groups.map((grp) => {
                const isExpanded = Boolean(expandedGroups[grp.group_id]);
                const lead = grp.members[0];
                return (
                  <tr
                    key={grp.group_id}
                    className="group transition hover:bg-[#F8FAFF]"
                  >
                    <td className="px-4 py-3 align-top">
                      <div className="flex items-start gap-2">
                        <div className="min-w-0 flex-1">
                          <button
                            type="button"
                            onClick={() => onSelectIncidentId(grp.lead_incident_id)}
                            className="text-left text-sm font-bold text-[#0B1739] hover:text-[#2563EB] hover:underline"
                          >
                            {grp.title_vi}
                          </button>
                          <p className="mt-0.5 line-clamp-2 text-[11px] text-[#64748B]">
                            {grp.summary_vi}
                          </p>
                          <div className="mt-1 flex flex-wrap items-center gap-1.5 text-[10px] text-[#475569]">
                            {lead?.affected_order_id && (
                              <span className="rounded bg-[#F1F5F9] px-1.5 py-0.5 font-mono">
                                {lead.affected_order_id}
                              </span>
                            )}
                            {lead?.affected_payment_id && (
                              <span className="rounded bg-[#F1F5F9] px-1.5 py-0.5 font-mono">
                                {lead.affected_payment_id}
                              </span>
                            )}
                            {grp.is_grouped && (
                              <button
                                type="button"
                                onClick={() =>
                                  setExpandedGroups((prev) => ({
                                    ...prev,
                                    [grp.group_id]: !prev[grp.group_id],
                                  }))
                                }
                                className="font-semibold text-[#2563EB] hover:underline"
                              >
                                {isExpanded
                                  ? "Ẩn cảnh báo thành phần ▲"
                                  : `Xem ${grp.total_alerts} cảnh báo thành phần ▼`}
                              </button>
                            )}
                          </div>
                          {grp.is_grouped && isExpanded && (
                            <ul className="mt-2 space-y-1 border-l-2 border-[#BFDBFE] pl-2.5">
                              {grp.members.map((m) => (
                                <li key={m.incident_id} className="flex items-center justify-between gap-2 text-[11px]">
                                  <button
                                    type="button"
                                    onClick={() => onSelectIncidentId(m.incident_id)}
                                    className="truncate font-medium text-[#1D4ED8] hover:underline"
                                  >
                                    {m.affected_order_id ?? m.incident_id} — {m.lifecycle_state_vi}
                                  </button>
                                  <span className="shrink-0 text-[10px] text-[#64748B]">
                                    {formatShortTime(m.last_observed_at)}
                                  </span>
                                </li>
                              ))}
                            </ul>
                          )}
                        </div>
                      </div>
                    </td>
                    <td className="px-3 py-3 align-top font-medium text-[#334155]">
                      {grp.category_label_vi}
                    </td>
                    <td className="px-3 py-3 align-top">
                      <span
                        className={`inline-flex rounded-full border px-2 py-0.5 text-[10px] font-semibold ${severityCls(
                          grp.severity,
                        )}`}
                      >
                        {grp.severity_vi}
                      </span>
                    </td>
                    <td className="px-3 py-3 align-top">
                      <span
                        className={`inline-flex rounded-full border px-2 py-0.5 text-[10px] font-semibold ${lifecycleCls(
                          grp.execution_state ?? grp.lifecycle_state,
                        )}`}
                      >
                        {grp.execution_state_vi ?? grp.lifecycle_state_vi}
                      </span>
                    </td>
                    <td className="px-3 py-3 align-top text-[11px] text-[#334155]">
                      <div className="font-semibold text-[#0B1739]">
                        {grp.recommended_action.actor_label_vi}
                      </div>
                      <div className="mt-0.5 line-clamp-2 text-[#64748B]">
                        {grp.recommended_action.action_vi}
                      </div>
                    </td>
                    <td className="px-3 py-3 text-right align-top whitespace-nowrap text-[11px] text-[#64748B]">
                      <div>{formatShortTime(grp.last_observed_at)}</div>
                      <button
                        type="button"
                        onClick={() => onSelectIncidentId(grp.lead_incident_id)}
                        className="mt-1 font-semibold text-[#2563EB] hover:underline"
                      >
                        Chi tiết →
                      </button>
                    </td>
                  </tr>
                );
              })
            )}
          </tbody>
        </table>
      </div>

      {/* Server-side Pagination Controls */}
      <div className="mt-3 flex items-center justify-between text-xs text-[#64748B]">
        <span>
          Trang <strong>{data?.page ?? page}</strong> · Tổng <strong>{data?.total ?? 0}</strong> sự
          cố ({data?.total_groups ?? 0} nhóm)
        </span>
        <div className="flex items-center gap-2">
          <button
            type="button"
            disabled={page <= 1}
            onClick={() => setPage((p) => Math.max(1, p - 1))}
            className="rounded-xl border border-[#E2E8F0] px-3 py-1 font-semibold text-[#334155] disabled:opacity-40"
          >
            ← Trang trước
          </button>
          <button
            type="button"
            disabled={!data?.has_more}
            onClick={() => setPage((p) => p + 1)}
            className="rounded-xl border border-[#E2E8F0] px-3 py-1 font-semibold text-[#334155] disabled:opacity-40"
          >
            Trang sau →
          </button>
        </div>
      </div>
    </section>
  );
}
