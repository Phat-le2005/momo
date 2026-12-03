"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { useExperienceSession } from "@/providers/ExperienceSessionProvider";
import { CaseMemoryPanel } from "@/components/experience/CaseMemoryPanel";
import { downloadWorkflow, getWorkflow, workflowRequest, type WorkflowReport } from "@/lib/case-workflow-api";

const scenarios = [
  ["payment_sync", "Payment đã xác thực, đơn chưa đồng bộ"],
  ["already_correct", "Đơn đã đúng — không cần hành động"],
  ["missing_payment", "Claim thiếu bằng chứng thanh toán"],
  ["duplicate_refund", "Yêu cầu hoàn tiền lặp"],
  ["provider_timeout", "Timeout nguồn MOCK (fault injection)"],
];
const labels: Record<string, string> = { COMPLETE: "Hoàn tất", NOT_REACHED: "Chưa tới", NOT_NEEDED: "Không cần thực hiện", RUNNING: "Đang xử lý", WAITING_APPROVAL: "Chờ phê duyệt", WAITING_EVIDENCE: "Chờ bằng chứng", BLOCKED: "Bị chặn", UNKNOWN: "Chưa xác định", FAILED: "Lỗi", VERIFIED: "Đã kiểm chứng", NO_ACTION: "Không cần hành động" };
const control = "rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm focus-visible:outline-2 focus-visible:outline-blue-600 disabled:opacity-50";
const primary = `${control} bg-blue-700! text-white font-semibold`;
const valueText = (v: unknown) => v == null ? "Chưa biết" : String(v);

export function CaseWorkflowPanel() {
  const { sessionToken, worldEpoch, bootstrap } = useExperienceSession();
  const scope = `${bootstrap?.session.session_id ?? ""}:${worldEpoch}`;
  // Keying discards every selection/filter/cursor when session or epoch changes.
  return <Workflow key={scope} token={sessionToken} scope={scope} epoch={worldEpoch} />;
}

function Workflow({ token, scope, epoch }: { token: string | null; scope: string; epoch: number }) {
  const [scenario, setScenario] = useState("payment_sync");
  const [seed, setSeed] = useState("20261130");
  const [caseId, setCaseId] = useState<string | null>(null);
  const [recentIds, setRecentIds] = useState<string[]>([]);
  const [report, setReport] = useState<WorkflowReport | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [role, setRole] = useState("ALL");
  const [search, setSearch] = useState("");
  const [selected, setSelected] = useState<string | null>(null);
  const [audience, setAudience] = useState<"customer" | "merchant" | "engineer">("merchant");
  const [highlightedEvidence, setHighlightedEvidence] = useState<string | null>(null);
  const [limit, setLimit] = useState(100);
  const inFlight = useRef(false);
  const lastCreateAt = useRef(0);
  const requestKey = useRef<string | null>(null);
  const storageKey = `finresolve.six-step.${scope}`;
  const alive = useRef(true);

  useEffect(() => {
    alive.current = true;
    const linked = new URL(window.location.href).searchParams.get("case");
    const saved = linked || window.sessionStorage.getItem(storageKey);
    if (saved) void Promise.resolve().then(() => {
      if (!alive.current) return;
      setCaseId(saved);
      try { const ids: unknown = JSON.parse(window.sessionStorage.getItem(`${storageKey}.history`) ?? "[]");
        setRecentIds(Array.isArray(ids) ? Array.from(new Set([saved, ...ids.filter((v): v is string => typeof v === "string")])) : [saved]);
      } catch { setRecentIds([saved]); }
    });
    return () => { alive.current = false; };
  }, [storageKey]);

  useEffect(() => {
    if (!token || !caseId) return;
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    async function poll() {
      try {
        const result = await getWorkflow(token!, caseId!, controller.signal);
        if (!controller.signal.aborted) { setReport(result); setError(null); }
      } catch (e) { if (!controller.signal.aborted) setError(e instanceof Error ? e.message : "Không tải được hồ sơ"); }
      if (!controller.signal.aborted) timer = setTimeout(poll, 1800);
    }
    void poll();
    return () => { controller.abort(); clearTimeout(timer); };
  }, [token, caseId]);

  async function create() {
    if (!token || inFlight.current || Date.now() - lastCreateAt.current < 1000) return;
    lastCreateAt.current = Date.now();
    inFlight.current = true; setBusy(true); setError(null);
    requestKey.current ??= crypto.randomUUID();
    try {
      const created = await workflowRequest<{ case_id: string }>(token, "/experience/case-workflow", {
        method: "POST", headers: { "X-Idempotency-Key": requestKey.current },
        body: JSON.stringify({ scenario, seed: Number(seed), world_epoch: epoch }),
      });
      if (!alive.current) return;
      setCaseId(created.case_id); setReport(null); setSelected(null); setRole("ALL"); setSearch("");
      window.sessionStorage.setItem(storageKey, created.case_id);
      const history = [created.case_id, ...recentIds.filter(id => id !== created.case_id)].slice(0, 30);
      setRecentIds(history); window.sessionStorage.setItem(`${storageKey}.history`, JSON.stringify(history));
      const url = new URL(window.location.href); url.searchParams.set("case", created.case_id);
      window.history.replaceState(null, "", url);
      requestKey.current = null;
    } catch (e) { if (alive.current) setError(e instanceof Error ? e.message : "Không tạo được hồ sơ; bấm lại để gửi cùng khóa chống trùng."); }
    finally { inFlight.current = false; if (alive.current) setBusy(false); }
  }

  async function approve() {
    const proposal = report?.proposals.find(p => p.status === "PROPOSED");
    if (!token || !proposal || inFlight.current) return;
    inFlight.current = true; setBusy(true); setError(null);
    try {
      await workflowRequest(token, `/actions/${encodeURIComponent(proposal.id)}/simulate-demo-approval`, {
        method: "POST", body: JSON.stringify({ reason: "Phê duyệt mô phỏng từ workspace sáu bước; chỉ nguồn MOCK." }),
      });
      if (alive.current) setReport(await getWorkflow(token, report!.case_id));
    } catch (e) { if (alive.current) setError(e instanceof Error ? e.message : "Không phê duyệt được"); }
    finally { inFlight.current = false; if (alive.current) setBusy(false); }
  }

  async function exportCase() {
    if (!token || !caseId) return;
    try { downloadWorkflow(await getWorkflow(token, caseId)); }
    catch (e) { setError(e instanceof Error ? e.message : "Không xuất được log"); }
  }
  const filtered = report?.events.filter(e => (role === "ALL" || e.actor_role === role) && (!search.trim() || JSON.stringify(e).toLocaleLowerCase().includes(search.trim().toLocaleLowerCase()))) ?? [];
  const event = report?.events.find(e => e.event_id === selected);
  const runId = typeof report?.initial.run_id === "string" ? report.initial.run_id : report?.runs[0]?.run_id;
  const tone = report && ["VERIFIED", "NO_ACTION"].includes(report.outcome) ? "border-emerald-300 bg-emerald-50" : "border-blue-200 bg-blue-50";

  return <section aria-label="Xử lý hồ sơ sáu bước" className="space-y-5 rounded-3xl border border-blue-200 bg-white p-4 shadow-sm sm:p-6">
    <div className="flex flex-wrap items-start justify-between gap-3">
      <div><p className="text-xs font-bold tracking-wide text-blue-700">FINRESOLVE · THỬ NGHIỆM NGHIỆP VỤ</p><h2 className="mt-1 text-xl font-bold">Từ bằng chứng đến kết quả được kiểm chứng</h2><p className="mt-2 text-sm text-slate-600">Một đơn MOCK 250.000đ · cùng phiên workspace · chỉ chạy khi bạn bấm nút.</p></div>
      <span className="rounded-full bg-amber-100 px-3 py-1 text-xs font-semibold text-amber-900">Nguồn: MOCK · suy luận: {report?.model_mode ?? "DEMO_RULES"}</span>
    </div>
    <div className="flex flex-wrap items-end gap-3">
      <label className="min-w-0 flex-1 basis-full text-sm font-medium sm:basis-auto">Tình huống<select aria-label="Tình huống chạy thử" className={`${control} mt-1 w-full`} value={scenario} disabled={busy} onChange={e => { setScenario(e.target.value); requestKey.current = null; }}>{scenarios.map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select></label>
      <label className="text-sm font-medium">Seed<input className={`${control} mt-1 block w-32`} type="number" min="0" max="2147483647" value={seed} disabled={busy} onChange={e => { setSeed(e.target.value); requestKey.current = null; }} /></label>
      <button type="button" onClick={() => void create()} disabled={!token || busy || !seed || !Number.isInteger(Number(seed))} className={primary}>{busy ? "Đang xử lý…" : "Chạy thử một đơn MOCK"}</button>
    </div>
    {error && <p role="alert" className="rounded-xl bg-red-50 p-3 text-sm text-red-800">{error} Hãy mở đúng workspace trong cùng tab; liên kết không cấp quyền cho phiên khác.</p>}
    {caseId && !report && <p role="status" className="text-sm">Đang đọc hồ sơ và điều tra bằng chứng…</p>}
    {recentIds.length > 0 && <label className="block text-sm font-medium">Hồ sơ đã chạy trong phiên<select aria-label="Hồ sơ đã chạy trong phiên" className={`${control} mt-1 block w-full sm:w-auto`} value={caseId ?? ""} onChange={e => {
      setCaseId(e.target.value); setReport(null); setSelected(null); setRole("ALL"); setSearch("");
      window.sessionStorage.setItem(storageKey, e.target.value);
      const url = new URL(window.location.href); url.searchParams.set("case", e.target.value); window.history.replaceState(null, "", url);
    }}>{recentIds.map(id => <option key={id}>{id}</option>)}</select></label>}
    {report && <>
      <div className={`rounded-2xl border p-4 ${tone}`} aria-live="polite">
        <div className="flex flex-wrap items-center justify-between gap-2"><h3 className="font-bold">Kết quả xử lý</h3><strong className="text-sm">{labels[report.outcome] ?? report.outcome}</strong></div>
        <p className="mt-2 text-sm leading-relaxed">{report.summary_vi}</p>
        <dl className="mt-4 grid min-w-0 grid-cols-1 gap-3 text-sm sm:grid-cols-2 xl:grid-cols-4">
          {[["Mã đơn", report.order_id], ["Số tiền", report.amount == null ? null : `${report.amount.toLocaleString("vi-VN")}đ`], ["Ban đầu → hiện tại", `${valueText(report.initial.initial_order_status)} → ${valueText(report.current.order_status)}`], ["Hồ sơ", `${report.case_state} · v${report.case_version}`], ["Vấn đề", scenarios.find(([k]) => k === report.initial.scenario)?.[1]], ["Bằng chứng đã đọc", `${report.evidence.filter(e => e.kind === "OBSERVED_FACT").length} dữ kiện nguồn · ${report.evidence.filter(e => e.kind === "CLAIM").length} claim`], ["Đề xuất / phê duyệt", `${report.proposals.map(p => p.action_type).join(", ") || "Chưa có"} · ${report.approvals.length ? "Đã duyệt MOCK" : "Chưa duyệt"}`], ["Thực thi / kiểm chứng", `${report.executions.length} execution · ${report.verifications.map(v => valueText(v.verdict)).join(", ") || (report.outcome === "NO_ACTION" ? "Đã đọc lại, không ghi" : "Chưa có verifier")}`]].map(([label, value]) => <div key={label} className="min-w-0"><dt className="text-xs text-slate-600">{label}</dt><dd className="mt-1 break-words font-medium">{valueText(value)}</dd></div>)}
        </dl>
        {report.unknowns.length > 0 && <p className="mt-3 text-sm"><b>Điều chưa biết:</b> {report.unknowns.join("; ")}</p>}
        <div className="mt-4 flex flex-wrap gap-2">
          {report.outcome === "WAITING_APPROVAL" && <button className={primary} type="button" disabled={busy} onClick={() => void approve()}>Phê duyệt mô phỏng</button>}
          <a href="#case-workflow-log" className={control}>Mở bằng chứng và nhật ký hồ sơ</a>
          {runId && <Link className={control} href={`/agent-console?source=guardian&case=${encodeURIComponent(report.case_id)}&run=${encodeURIComponent(runId)}`}>Xem nhật ký Agent</Link>}
          <button className={control} type="button" onClick={() => void exportCase()}>Xuất log toàn hồ sơ</button>
        </div>
      </div>
      <ol className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-3" aria-label="Tiến độ sáu bước">
        {report.steps.map((step, i) => <li key={step.name} className={`rounded-2xl border p-4 ${step.status === "COMPLETE" || step.status === "NOT_NEEDED" ? "border-emerald-200 bg-emerald-50/40" : "border-slate-200"}`}><div className="flex flex-wrap justify-between gap-2"><h3 className="font-bold">{i + 1}. {step.name}</h3><span className="text-xs font-medium">{labels[step.status] ?? step.status}</span></div><p className="mt-2 text-sm leading-relaxed text-slate-600">{step.reason_vi}</p></li>)}
      </ol>
      {report.explanation && (
        <section aria-label="Giải thích quyết định và bằng chứng" className="space-y-4 rounded-2xl border border-indigo-200 bg-indigo-50/40 p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 className="font-bold text-slate-900">Giải thích quyết định &amp; liên kết bằng chứng</h3>
              <p className="text-xs text-slate-600">
                Vòng lập lại kế hoạch: {report.explanation.replanning_rounds} · Lý do dừng: {report.explanation.stop_reason} · Lifecycle: {report.explanation.reasoning_lifecycle}
              </p>
            </div>
            <div className="flex flex-wrap gap-1" role="tablist" aria-label="Góc nhìn giải thích">
              {([["customer", "Khách hàng"], ["merchant", "Merchant"], ["engineer", "Kỹ sư"]] as const).map(([key, tabLabel]) => (
                <button
                  key={key}
                  type="button"
                  role="tab"
                  aria-selected={audience === key}
                  onClick={() => setAudience(key)}
                  className={`rounded-lg px-3 py-1 text-xs font-semibold ${audience === key ? "bg-indigo-700 text-white" : "border border-slate-300 bg-white text-slate-700"}`}
                >
                  {tabLabel}
                </button>
              ))}
            </div>
          </div>
          <p className="rounded-xl border border-indigo-100 bg-white p-3 text-sm leading-relaxed text-slate-800">
            {audience === "customer"
              ? report.explanation.audience_views.customer_vi
              : audience === "engineer"
                ? report.explanation.audience_views.engineer_vi
                : report.explanation.audience_views.merchant_vi}
          </p>
          <div className="grid grid-cols-1 gap-3 lg:grid-cols-2">
            <div className="rounded-xl border border-slate-200 bg-white p-3 text-xs space-y-1.5">
              <h4 className="font-bold text-slate-900">Vì sao chọn hành động: {report.explanation.action_rationale.selected_action}</h4>
              <p className="text-slate-700">{report.explanation.action_rationale.why_selected_vi}</p>
              <p className="text-slate-500"><b>Phương án đã loại:</b> {report.explanation.action_rationale.alternatives_considered_vi}</p>
              {report.explanation.action_rationale.verified_postconditions.length > 0 && (
                <p className="text-emerald-700"><b>Hậu điều kiện đã kiểm chứng:</b> {report.explanation.action_rationale.verified_postconditions.join(", ")}</p>
              )}
            </div>
            <div className="rounded-xl border border-slate-200 bg-white p-3 text-xs space-y-1.5">
              <h4 className="font-bold text-slate-900">Giả thuyết đã đánh giá ({report.explanation.hypotheses.length})</h4>
              {report.explanation.hypotheses.length > 0 ? (
                <ul className="space-y-1.5">
                  {report.explanation.hypotheses.map((h) => (
                    <li key={`${h.code}-${h.status}`} className="rounded-lg border border-slate-100 bg-slate-50 p-2">
                      <div className="flex flex-wrap items-center justify-between gap-1">
                        <span className="font-semibold text-slate-900">{h.description}</span>
                        <span className={`rounded px-1.5 py-0.5 text-[10px] font-bold ${h.status === "SUPPORTED" ? "bg-emerald-100 text-emerald-800" : h.status === "CONTRADICTED" ? "bg-rose-100 text-rose-800" : "bg-amber-100 text-amber-800"}`}>
                          {h.status}
                        </span>
                      </div>
                      <p className="mt-1 text-slate-600">{h.rationale_vi}</p>
                      {(h.supporting_evidence_refs.length > 0 || h.contradicting_evidence_refs.length > 0) && (
                        <div className="mt-1 flex flex-wrap gap-1">
                          {h.supporting_evidence_refs.map((ref) => (
                            <button key={`sup-${ref}`} type="button" onClick={() => setHighlightedEvidence(ref)} className="rounded bg-emerald-50 px-1.5 py-0.5 font-mono text-[10px] text-emerald-800 underline">
                              +{ref}
                            </button>
                          ))}
                          {h.contradicting_evidence_refs.map((ref) => (
                            <button key={`con-${ref}`} type="button" onClick={() => setHighlightedEvidence(ref)} className="rounded bg-rose-50 px-1.5 py-0.5 font-mono text-[10px] text-rose-800 underline">
                              -{ref}
                            </button>
                          ))}
                        </div>
                      )}
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="text-slate-500">Hồ sơ được xử lý trực tiếp qua đường tất định (không phát sinh giả thuyết xung đột cần kiểm chứng thêm).</p>
              )}
            </div>
          </div>
          {report.explanation.evidence_links.length > 0 && (
            <div className="rounded-xl border border-slate-200 bg-white p-3 text-xs space-y-2">
              <h4 className="font-bold text-slate-900">Liên kết bằng chứng → kết luận ({report.explanation.evidence_links.length})</h4>
              <div className="flex flex-wrap gap-1.5">
                {report.explanation.evidence_links.map((ev) => (
                  <button
                    key={ev.evidence_id}
                    type="button"
                    onClick={() => setHighlightedEvidence(highlightedEvidence === ev.evidence_id ? null : ev.evidence_id)}
                    className={`rounded-lg border px-2 py-1 text-left ${highlightedEvidence === ev.evidence_id ? "border-indigo-600 bg-indigo-100 font-semibold" : "border-slate-200 bg-slate-50"}`}
                  >
                    <span className="font-mono">{ev.evidence_id}</span> · {ev.kind ?? "FACT"} ({ev.source ?? "SOURCE"})
                    {ev.linked_hypotheses.length > 0 ? ` → ${ev.linked_hypotheses.join(", ")}` : ""}
                  </button>
                ))}
              </div>
              {highlightedEvidence && (
                <pre className="max-h-48 overflow-auto rounded-lg bg-slate-950 p-2 text-[11px] text-slate-100">
                  {JSON.stringify(report.evidence.find((e) => String(e.id) === highlightedEvidence) ?? { evidence_id: highlightedEvidence, note: "Tham chiếu từ giả thuyết suy luận" }, null, 2)}
                </pre>
              )}
            </div>
          )}
        </section>
      )}
      <details><summary className="cursor-pointer text-sm font-semibold">Bằng chứng nguồn, đề xuất và hậu điều kiện (JSON kỹ thuật)</summary><pre className="mt-2 max-h-96 overflow-auto rounded-xl bg-slate-950 p-3 text-xs whitespace-pre-wrap break-all text-slate-100">{JSON.stringify({ evidence: report.evidence, proposals: report.proposals, approvals: report.approvals, executions: report.executions, verifications: report.verifications }, null, 2)}</pre></details>
      {token && <CaseMemoryPanel key={report.case_id} token={token} caseId={report.case_id} />}
      <div id="case-workflow-log" className="min-w-0 scroll-mt-5 space-y-3">
        <h3 className="font-bold">Nhật ký toàn hồ sơ · {report.case_id}</h3>
        <p className="text-xs text-slate-600">{report.runs.length} lượt xử lý (run ID riêng). Đang lọc {filtered.length}/{report.total_events} sự kiện · {report.history_complete ? "Đã tải đủ lịch sử hiện có" : "Lịch sử chưa đủ"}. Cập nhật tự động.</p>
        <div className="flex flex-wrap gap-2"><label className="text-sm">Vai trò<select aria-label="Lọc vai trò hồ sơ" className={`${control} ml-2`} value={role} onChange={e => setRole(e.target.value)}><option value="ALL">Tất cả vai trò</option>{Array.from(new Set(report.events.map(e => e.actor_role))).map(r => <option key={r}>{r}</option>)}</select></label><input className={`${control} min-w-0 flex-1`} aria-label="Tìm sự kiện hồ sơ" placeholder="Tìm sự kiện, tool, mã bằng chứng…" value={search} onChange={e => setSearch(e.target.value)} /><button type="button" className={control} onClick={() => { setRole("ALL"); setSearch(""); setSelected(null); setLimit(100); }}>Bỏ lọc</button></div>
        <div className="max-h-80 overflow-auto rounded-xl border border-slate-200"><table className="w-full text-left text-xs"><thead className="sticky top-0 bg-slate-100"><tr><th className="p-2"># / Bước</th><th className="p-2">Vai trò / sự kiện</th><th className="p-2">Thông điệp</th></tr></thead><tbody>{filtered.slice(-limit).map(e => <tr key={e.event_id} className={selected === e.event_id ? "bg-blue-100" : "border-t border-slate-100"}><td className="p-2 align-top">{e.seq}<br />{e.business_step}</td><td className="p-2 align-top"><button className="break-all text-left font-semibold text-blue-800 underline" type="button" onClick={() => setSelected(e.event_id)}>{e.actor_role}<br />{e.kind}</button></td><td className="min-w-24 p-2 align-top"><time>{new Date(e.timestamp).toLocaleTimeString("vi-VN")}</time><p className="mt-1">{e.decision_summary ?? e.title_vi}</p></td></tr>)}</tbody></table></div>
        {filtered.length > limit && <button className={control} type="button" onClick={() => setLimit(n => n + 200)}>Xem thêm lịch sử ({Math.min(limit, filtered.length)}/{filtered.length})</button>}
        {event && <div><h4 className="text-sm font-semibold">Input / Output · {event.event_id}</h4><pre className="mt-2 max-h-80 overflow-auto rounded-xl bg-slate-950 p-3 text-xs whitespace-pre-wrap break-all text-slate-100">{JSON.stringify(event, null, 2)}</pre></div>}
        <p className="text-xs text-slate-500">Số lần gửi provider: {valueText(report.metrics.provider_calls)} · Plan hợp lệ: {valueText(report.metrics.schema_valid_plans)} · Bước nghiệp vụ hoàn tất: {valueText(report.metrics.completed_business_steps)}/6. Xuất log luôn lấy toàn hồ sơ, kể cả dòng đang bị lọc.</p>
      </div>
    </>}
  </section>;
}
