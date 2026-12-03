"use client";

import Link from "next/link";
import { useEffect, useState, type FormEvent } from "react";
import { BenchmarkPanel, ExecutionGraph, HealthPanel, OverviewPanel, Table, type BenchmarkReport, type Health, type Resources, type Row } from "./views";
import css from "./platform.module.css";

const titles = {
  overview: "Tổng quan", cases: "Hồ sơ sự cố", commerce: "Thanh toán và tài khoản",
  agents: "Theo dõi agent", gateway: "LLM Gateway", benchmark: "Benchmark", costs: "Chi phí AI",
  safety: "An toàn và phê duyệt", audit: "Nhật ký", health: "Sức khỏe hệ thống", settings: "Cấu hình",
};
type View = keyof typeof titles;
const sections: { label: string; views: [View, ...View[]] }[] = [
  { label: "Tổng quan", views: ["overview"] },
  { label: "Hồ sơ", views: ["cases"] },
  { label: "Giao dịch", views: ["commerce"] },
  { label: "Vận hành AI", views: ["agents", "gateway", "benchmark", "costs"] },
  { label: "Kiểm soát", views: ["safety", "audit"] },
  { label: "Hệ thống", views: ["health", "settings"] },
];
type Workspace = { id: string; merchant: string };
type Register = { payments: Row[]; refunds: Row[]; roles: Row[] };
type Data = {
  cases?: Row[]; tasks?: Row[]; timeline?: Row[]; memory?: Row[]; verifications?: Row[];
  usage?: Row[]; billing?: Row[]; proposals?: Row[]; audit?: Row[]; events?: Row[];
  workspaces?: Workspace[]; register?: Register | null; graph?: Row[]; tools?: Row[]; decisions?: Row[];
  quotas?: Row[];
};
const limited = "Hiển thị tối đa 50 bản ghi trong khoảng đã chọn.";
const api = "/api/v1/platform/status";

function read<T>(view: string, days: string, workspace: string, authorization: string, signal: AbortSignal): Promise<T> {
  const params = new URLSearchParams({ view, days });
  if (workspace) params.set("workspace", workspace);
  return fetch(api + "?" + params, { cache: "no-store", headers: { Authorization: authorization }, signal }).then((response) => {
    if (!response.ok) throw new Error(String(response.status));
    return response.json() as Promise<T>;
  });
}

function usePlatform<T>(view: string, days: string, workspace: string, authorization: string,
  active: boolean, refresh: number, interval?: number) {
  const key = view + ":" + days + ":" + workspace;
  const [result, setResult] = useState<{ key: string; data?: T; error?: string }>();
  useEffect(() => {
    if (!active) return;
    const controller = new AbortController();
    let next: ReturnType<typeof setTimeout>;
    const update = async () => {
      try {
        const data = await read<T>(view, days, workspace, authorization, controller.signal);
        if (!controller.signal.aborted) setResult({ key, data });
      } catch (error) {
        if (!controller.signal.aborted) setResult((prev) => ({
          key, data: prev?.key === key ? prev.data : undefined,
          error: error instanceof Error ? error.message : "",
        }));
      } finally {
        if (interval && !controller.signal.aborted) next = setTimeout(() => void update(), interval);
      }
    };
    void update();
    return () => { clearTimeout(next); controller.abort(); };
  }, [active, authorization, days, interval, key, refresh, view, workspace]);
  return active && result?.key === key ? result : undefined;
}

export default function PlatformOperations() {
  const [authorization, setAuthorization] = useState<string>();
  const [signInError, setSignInError] = useState("");
  const [signingIn, setSigningIn] = useState(false);

  async function signIn(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (signingIn) return;
    const form = event.currentTarget;
    const password = new FormData(form).get("password");
    if (typeof password !== "string" || !password) return;
    setSigningIn(true);
    setSignInError("");
    form.reset();
    try {
      const credentials = "Basic " + btoa("platform:" + password);
      await read<unknown>("overview", "7", "", credentials, AbortSignal.timeout(9000));
      setAuthorization(credentials);
    } catch (error) {
      const code = error instanceof Error ? error.message : "";
      setSignInError(code === "401" ? "Mật khẩu Platform không đúng."
        : code === "403" ? "Quyền truy cập Platform chưa được bật trong môi trường này."
        : "Chưa kết nối được với cổng quản trị. Vui lòng thử lại.");
    } finally {
      setSigningIn(false);
    }
  }

  function signOut() {
    setAuthorization(undefined);
    setSignInError("");
  }

  if (authorization) return <PlatformConsole authorization={authorization} onSignOut={signOut} />;

  return <div className={css.workspace}>
    <header className={css.pageHead}><div><h1>Quản trị hệ thống</h1><p>Theo dõi agent, kiểm soát và tình trạng hệ thống.</p></div></header>
    <section className={css.signIn} aria-labelledby="platform-sign-in">
      <h2 id="platform-sign-in">Đăng nhập Platform</h2>
      <p>Phần quản trị dùng mật khẩu Platform. Phiên Operator vẫn nằm trong không gian vận hành.</p>
      <form onSubmit={signIn} className={css.signInForm}>
        <input type="text" name="username" autoComplete="username" value="platform" readOnly hidden />
        <label htmlFor="platform-password">Mật khẩu Platform</label>
        <input id="platform-password" name="password" type="password" autoComplete="current-password" required />
        {signInError && <p className={css.alert} role="alert">{signInError}</p>}
        <div className={css.actions}>
          <button className="fr-button fr-primary" type="submit" disabled={signingIn}>{signingIn ? "Đang xác thực…" : "Đăng nhập"}</button>
          <Link className="fr-link" href="/experience">Về Tổng quan</Link>
        </div>
      </form>
    </section>
  </div>;
}

function PlatformConsole({ authorization, onSignOut }: { authorization: string; onSignOut: () => void }) {
  const [view, setView] = useState<View>("overview");
  const [days, setDays] = useState("7");
  const [workspace, setWorkspace] = useState("");
  const [refresh, setRefresh] = useState(0);
  const [caseId, setCaseId] = useState("");
  const [workspaceList, setWorkspaceList] = useState<Workspace[]>([]);
  const data = usePlatform<Data & Parameters<typeof OverviewPanel>[0]["data"] & BenchmarkReport & Row>(
    view, days, view === "commerce" ? workspace : "", authorization, view !== "health", refresh,
  );
  const health = usePlatform<Health>("status", "1", "", authorization, view === "health" || view === "overview", refresh, 15000);
  const metrics = usePlatform<Resources>("resources", "1", "", authorization, view === "health", refresh, 15000);
  useEffect(() => {
    const sync = () => {
      const value = window.location.hash.slice(1);
      if (Object.hasOwn(titles, value)) setView(value as View);
      else setView("overview");
    };
    sync();
    window.addEventListener("hashchange", sync);
    return () => window.removeEventListener("hashchange", sync);
  }, []);
  if (data?.data?.workspaces && data.data.workspaces !== workspaceList) setWorkspaceList(data.data.workspaces);
  const current = data?.data;
  const section = sections.find(item => item.views.includes(view));
  const windowScoped = !["health", "benchmark", "settings"].includes(view);
  const issue = data?.error ?? health?.error ?? metrics?.error;
  const restricted = [data?.error, health?.error, metrics?.error].some(code => code === "401" || code === "403");
  const filtered = (entries?: Row[]) => caseId ? entries?.filter((row) => row.case_id === caseId) : entries;

  if (restricted) return <div className={css.workspace}>
    <header className={css.pageHead}><h1>Quản trị hệ thống</h1></header>
    <div className={css.alert} role="alert">Cổng quản trị yêu cầu xác thực lại.</div>
    <div><button className="fr-button fr-primary" type="button" onClick={onSignOut}>Đăng nhập lại</button></div>
  </div>;

  return <div className={css.workspace}>
    <header className={css.pageHead}>
      <div><h1>Quản trị hệ thống</h1><p>Theo dõi agent, kiểm soát và tình trạng hệ thống.</p></div>
      <button type="button" className="fr-button" onClick={onSignOut}>Đăng xuất Platform</button>
    </header>
    <nav aria-label="Nhóm chức năng quản trị" className={css.sectionNav}>
      {sections.map(item => <a href={"#" + item.views[0]} key={item.label}
        aria-current={section === item ? "location" : undefined}>{item.label}</a>)}
    </nav>
    {section && section.views.length > 1 && <nav aria-label={section.label} className={css.subNav}>
      {section.views.map(id => <a key={id} href={"#" + id} aria-current={view === id ? "page" : undefined}>{titles[id]}</a>)}
    </nav>}
    <div className={css.contentHead}>
      <h2>{titles[view]}</h2>
        {windowScoped && <label className={css.filter}>Khoảng thời gian <select value={days} onChange={(e) => setDays(e.target.value)}>
          <option value="1">Hôm nay</option><option value="7">7 ngày gần nhất</option><option value="30">30 ngày gần nhất</option>
        </select></label>}
    </div>
      {issue && <div role="alert" className={css.notice}><span>Có nguồn dữ liệu chưa phản hồi.</span>
        <button type="button" className="fr-button" onClick={() => setRefresh(value => value + 1)}>Thử lại</button></div>}
      {!current && !data?.error && view !== "health" && <p role="status" className={css.empty}>Đang đọc dữ liệu…</p>}
      {view === "overview" && current && <OverviewPanel data={current} health={health?.data} />}
      {view === "health" && <HealthPanel metrics={metrics?.data} health={health?.data} />}
      {view === "benchmark" && current && <BenchmarkPanel report={current} />}
      {view === "cases" && current && <Table title="Hồ sơ tiếp nhận" rows={current.cases} description={limited}
        fields={{ id: "Mã hồ sơ", type: "Loại", state: "Trạng thái", created_at: "Tiếp nhận" }} />}
      {view === "commerce" && <>
        <label className={css.filter}>Workspace <select value={workspace} onChange={(e) => setWorkspace(e.target.value)} disabled={!workspaceList.length}>
          <option value="">Workspace đầu tiên</option>{workspaceList.map((item) => <option key={item.id} value={item.id}>{item.merchant} · {item.id.slice(-8)}</option>)}
        </select></label>
        {current && <>
          <Table title="Giao dịch Stripe Sandbox" rows={current.register?.payments} description={limited}
            fields={{ id: "Giao dịch", status: "Trạng thái", amount_vnd: "Số tiền (VND)", refunded_amount_vnd: "Đã hoàn (VND)", reconciliation_status: "Đối soát", created_at: "Thời gian" }} />
          <Table title="Yêu cầu hoàn tiền" rows={current.register?.refunds} description={limited}
            fields={{ id: "Yêu cầu", status: "Trạng thái", requested_amount_vnd: "Số tiền (VND)", created_at: "Thời gian" }} />
          <Table title="Tài khoản vận hành FinShop" rows={current.register?.roles} description="Thống kê theo vai trò hiện tại của merchant."
            fields={{ role: "Vai trò", is_active: "Đang hoạt động", count: "Số tài khoản" }} />
        </>}
      </>}
      {view === "agents" && current && <>
        {(current.timeline?.length || current.tasks?.length) ? <label className={css.filter}>Hồ sơ <select value={caseId} onChange={(e) => setCaseId(e.target.value)}>
          <option value="">Tất cả</option>{[...new Set([...(current.timeline ?? []), ...(current.tasks ?? [])].map((r) => r.case_id).filter((id): id is string => typeof id === "string"))].map((id) => <option key={id}>{id}</option>)}
        </select></label> : null}
        <ExecutionGraph rows={filtered(current.graph) ?? []} />
        <Table title="Timeline · Fast Path" rows={filtered(current.timeline)} description={limited}
          fields={{ created_at: "Thời gian", case_id: "Hồ sơ", kind: "Sự kiện", job_id: "Job" }} />
        <Table title="Parallel Agents" rows={filtered(current.tasks)} fields={{ case_id: "Hồ sơ", role: "Vai trò", state: "Trạng thái", created_at: "Thời gian" }} />
        <div className={css.two}>
          <Table title="Shared Memory" rows={filtered(current.memory)} fields={{ case_id: "Hồ sơ", execution_mode: "Chế độ", status: "Trạng thái", version: "Phiên bản" }} />
          <Table title="Tool Calls · Shared Reads" rows={filtered(current.tools)} fields={{ case_id: "Hồ sơ", use_kind: "Cách sử dụng", state: "Trạng thái", started_at: "Bắt đầu" }} />
        </div>
        <Table title="Verifier" rows={filtered(current.verifications)} fields={{ case_id: "Hồ sơ", verdict: "Kết quả", checked_at: "Xác minh lúc" }} />
      </>}
      {(view === "gateway" || view === "costs") && current && <>
        {view === "gateway" && <Table title="Routing & Quota" rows={current.quotas}
          fields={{ model: "Model", project: "Project", rpm: "RPM", tpm: "TPM", rpd: "RPD", expires: "Hết hạn", state: "Trạng thái" }} />}
        <Table title="Sử dụng và chi phí ước tính" rows={current.usage} description="Lượt gọi đã ghi, theo model và trạng thái. Lượt thiếu giá không được cộng vào ước tính."
          fields={{ model: "Model", status: "Kết quả", attempts: "Lượt gọi", retries: "Retry", tokens: "Token", latency_ms: "Latency TB (ms)", priced: "Lượt có giá", estimate_usd: "Ước tính (USD)" }} />
        {view === "costs" && <Table title="Chi phí thực tế theo hóa đơn" rows={current.billing} description="Hóa đơn theo project và tháng. Một hóa đơn có thể bao gồm nhiều hệ thống."
          fields={{ project: "Project", invoice_month: "Tháng", currency: "Tiền tệ", net_cost: "Chi phí" }} />}
        {view === "gateway" && <section className={css.panel}><h2>Quản trị API key và model</h2><p className={css.note}>Màn hình quản trị Gateway hiện có dùng quyền operator và token Gateway riêng.</p><Link className={css.link} href="/admin/gemini-gateway" prefetch={false} target="_blank">Mở cấu hình Gemini Gateway ↗</Link></section>}
      </>}
      {view === "safety" && current && <>
        <Table title="Đề xuất và Safety Gate" rows={current.proposals} fields={{ case_id: "Hồ sơ", action_type: "Hành động", risk_level: "Rủi ro", status: "Trạng thái" }} />
        <Table title="Quyết định phê duyệt" rows={current.decisions} fields={{ case_id: "Hồ sơ", decision: "Quyết định", approver_role: "Vai trò", policy_version: "Phiên bản chính sách", created_at: "Thời gian" }} />
        <section className={css.panel}><h2>Chính sách và xử lý phê duyệt</h2><p className={css.note}>Các công cụ thao tác yêu cầu quyền operator và workspace tương ứng.</p>
          <div className={css.actions}><Link className={css.link} href="/policies" prefetch={false} target="_blank">Mở chính sách ↗</Link><Link className={css.link} href="/experience/approvals" prefetch={false} target="_blank">Mở hàng chờ phê duyệt ↗</Link></div></section>
      </>}
      {view === "audit" && current && <>
        <Table title="Nhật ký quyền workspace" rows={current.audit} description={limited}
          fields={{ created_at: "Thời gian", operation: "Hoạt động", actor_operator: "Người thực hiện", workspace_id: "Workspace" }} />
        <Table title="Nhật ký hồ sơ" rows={current.events} fields={{ created_at: "Thời gian", case_id: "Hồ sơ", type: "Sự kiện" }} />
      </>}
      {view === "settings" && current && <Table title="Cấu hình hiệu lực" rows={Object.entries({
        environment: "Môi trường", parallel_tools: "Parallel Tools", shared_reads: "Shared Reads",
        caro: "CARO", gateway: "Gemini Gateway", autonomous_recovery: "Tự động phục hồi",
      }).map(([key, label]) => ({ label, value: current[key] }))}
        fields={{ label: "Thông số", value: "Giá trị" }} description="Các cờ runtime do cấu hình triển khai quản lý. Quyền đọc trang này thuộc vai trò platform." />}
  </div>;
}
