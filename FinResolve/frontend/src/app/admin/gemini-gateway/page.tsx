"use client";

import { type FormEvent, useState } from "react";

import { API_BASE_URL } from "@/lib/api";

import styles from "./page.module.css";

const endpoint = `${API_BASE_URL}/api/v1/admin/gemini-gateway`;
const taskTypes = ["PLANNER", "CORRELATION", "ROLE_SELECTION", "ROLE_SYNTHESIS", "STRUCTURED"];
const number = new Intl.NumberFormat("vi-VN");

type Account = {
  id: string; label: string; project: string; models: string[];
  enabled: boolean; failover: boolean; health: string; checked_at: number;
};
type Quota = {
  project: string; model: string; quota_state: string; expires_at: number | null;
  rpm: number; rpm_limit: number; tpm_reserved: number; tpm_limit: number;
  rpd: number; rpd_limit: number; queue_depth: number; cooldown_reason: string | null;
};
type Usage = {
  account_id: string; project: string; model: string; kind: string;
  requests: number; errors: number; http_429: number; http_503: number;
  input_tokens: number | null; output_tokens: number | null; thinking_tokens: number | null;
  avg_latency_ms: number | null; paid_estimate_usd: number | null; priced_requests: number;
};
type Status = {
  enabled: boolean; env_pool: boolean; accounts: Account[]; models: Quota[]; usage: Usage[];
  rpd_resets_at: number; usage_hours: number;
  actual_billing: { project: string; invoice_month: string; currency: string; net_cost: string }[];
};

const healthLabels: Record<string, string> = {
  VERIFIED: "Đã xác minh", MODEL_VERIFIED: "Đã kiểm tra model", STALE: "Hết hạn xác minh", KEY_REJECTED: "Key bị từ chối",
  CHECK_FAILED: "Kiểm tra thất bại", REMOVED: "Đã xóa",
};
const dateTime = (seconds: number) => new Date(seconds * 1000).toLocaleString("vi-VN");
const count = (value: number | null) => value === null ? "—" : number.format(value);
const projectLabel = (value: string) => value === "env-shared" ? "Nhóm key từ .env" : value;
const quotaReady = (state: string) => state === "VERIFIED" || state === "LOCAL_CAP";

export default function GeminiGatewayPage() {
  const [token, setToken] = useState("");
  const [snapshot, setSnapshot] = useState<Status | null>(null);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [failed, setFailed] = useState(false);

  async function request<T>(path: string, method = "GET", body?: unknown): Promise<T> {
    const response = await fetch(`${endpoint}${path}`, {
      method, cache: "no-store",
      headers: { "Content-Type": "application/json", "X-Gemini-Admin-Token": token },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    const data = response.status !== 204 ? await response.json() : null;
    if (!response.ok) {
      if (response.status === 401) setSnapshot(null);
      const reason = data?.error?.details?.reason;
      throw new Error(reason ?? data?.error?.message ?? `HTTP ${response.status}`);
    }
    return data;
  }

  async function run(action?: () => Promise<unknown>, done = "") {
    setBusy(true);
    setFailed(false);
    setNotice("");
    try {
      await action?.();
      setSnapshot(await request<Status>("/status"));
      setNotice(done);
    } catch (error) {
      setFailed(true);
      setNotice(error instanceof Error ? error.message : "Không thể kết nối gateway.");
      if (action) {
        try {
          setSnapshot(await request<Status>("/status"));
        } catch {
          // Keep the original operation error visible.
        }
      }
    } finally {
      setBusy(false);
    }
  }

  async function addAccount(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const data = new FormData(form);
    const secret = form.elements.namedItem("api_key") as HTMLInputElement;
    const api_key = secret.value;
    secret.value = "";
    await run(
      () => request("/accounts", "POST", {
        label: data.get("label"), project: data.get("project"), api_key,
        models: String(data.get("models")).split(",").map(model => model.trim()).filter(Boolean),
        failover: data.get("failover") === "on",
      }),
      "Key đã được xác minh và lưu ở trạng thái tắt.",
    );
  }

  async function setQuota(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const rpm = Number(data.get("provider_rpm"));
    const tpm = Number(data.get("provider_tpm"));
    const rpd = Number(data.get("provider_rpd"));
    const rate = (name: string) => String(data.get(name) ?? "").trim() || null;
    await run(
      () => request(`/projects/${encodeURIComponent(String(data.get("project")))}/models/${encodeURIComponent(String(data.get("model")))}`, "PUT", {
        provider_rpm: rpm, provider_tpm: tpm, provider_rpd: rpd || null,
        rpm: Number(data.get("rpm")), tpm: Number(data.get("tpm")), rpd: Number(data.get("rpd")),
        observed_at: new Date(String(data.get("observed_at"))).toISOString(),
        evidence_ref: data.get("evidence_ref"), tasks: data.getAll("tasks"),
        max_difficulty: Number(data.get("max_difficulty")),
        input_rate: rate("input_rate"), output_rate: rate("output_rate"), cached_rate: rate("cached_rate"),
      }),
      "Đã ghi hạn mức của Project và model.",
    );
  }

  return (
    <main className={styles.main}>
      <header>
        <h1>Gemini Gateway</h1>
        <p>Quản lý key, hạn mức dùng chung, request và chi phí của FinResolve.</p>
      </header>
      <form className={styles.login} onSubmit={event => { event.preventDefault(); void run(); }}>
        <label>Token quản trị<input required type="password" value={token} autoComplete="off"
          onChange={event => { setToken(event.target.value); setSnapshot(null); }} /></label>
        <button disabled={busy} type="submit">{snapshot ? "Làm mới số liệu" : "Kết nối"}</button>
      </form>
      {notice && <p role={failed ? "alert" : "status"} className={failed ? styles.error : styles.notice}>{notice}</p>}
      {snapshot && <>
        <p className={styles.notice}>
          {snapshot.enabled ? "Gateway đang nhận yêu cầu" : "Gateway đang tắt"} · Số liệu {snapshot.usage_hours} giờ · RPD đặt lại lúc {dateTime(snapshot.rpd_resets_at)}
          {snapshot.env_pool && <><br />Các key từ .env dùng chung trần cục bộ. Project và quota Google chưa được đối chiếu.</>}
        </p>
        <section>
          <h2>Tài khoản</h2>
          <div className={styles.scroll}><table>
            <thead><tr><th>Tên và Project</th><th>Model</th><th>Trạng thái</th><th>Thao tác</th></tr></thead>
            <tbody>{snapshot.accounts.map(account => <tr key={account.id}>
              <td>{account.label}<br /><small>{projectLabel(account.project)}{account.failover && " · Dự phòng"}</small></td>
              <td>{account.models.length ? account.models.map(model => <div key={model}>
                {model}
                {!snapshot.models.some(row => row.project === account.project && row.model === model && quotaReady(row.quota_state)) &&
                  <small> · Chờ xác nhận quota</small>}
                {snapshot.enabled && account.enabled && (account.health === "VERIFIED" || account.health === "MODEL_VERIFIED") &&
                  snapshot.models.some(row => row.project === account.project && row.model === model && quotaReady(row.quota_state)) &&
                  <button className={styles.probe} disabled={busy}
                    onClick={() => void run(() => request('/accounts/' + account.id + '/probe/' + encodeURIComponent(model), "POST"), "Gemini đã trả phản hồi cho mẫu kiểm tra.")}>
                    Gọi thử
                  </button>}
              </div>) : "—"}</td>
              <td>{account.enabled ? "Đã bật" : "Đã tắt"} · {healthLabels[account.health] ?? account.health}<br />
                <small>{dateTime(account.checked_at)}</small></td>
              <td>{account.health !== "REMOVED" && <div className={styles.actions}>
                <button disabled={busy} onClick={() => void run(() => request(`/accounts/${account.id}/health`, "POST", {}))}>Kiểm tra lại</button>
                <button disabled={busy} onClick={() => void run(() => request(`/accounts/${account.id}`, "PATCH", { enabled: !account.enabled }))}>{account.enabled ? "Tắt" : "Bật"}</button>
                <button disabled={busy} className={styles.danger} onClick={() => {
                  if (window.confirm(`Xóa key đã lưu cho ${account.label}?`)) void run(() => request(`/accounts/${account.id}`, "DELETE"));
                }}>Xóa</button>
              </div>}</td>
            </tr>)}</tbody>
          </table></div>
          {snapshot.accounts.length === 0 && <p>Chưa có tài khoản đã đăng ký.</p>}
          <details>
            <summary>Thêm key</summary>
            <form className={styles.grid} onSubmit={addAccount} autoComplete="off">
              <label>Tên tài khoản<input name="label" required maxLength={64} /></label>
              <label>Số Project Google Cloud<input name="project" required pattern="[0-9]{1,24}" inputMode="numeric" /></label>
              <label>Gemini API key<input name="api_key" required type="password" minLength={16} maxLength={256} /></label>
              <label>Model, cách nhau bằng dấu phẩy<input name="models" required placeholder="gemini-3.5-flash-lite" /></label>
              <label className={styles.inline}><input name="failover" type="checkbox" />Cho phép dùng dự phòng</label>
              <button type="submit" disabled={busy}>Xác minh và lưu</button>
            </form>
          </details>
        </section>
        <section>
          <h2>Hạn mức theo Project và model</h2>
          <div className={styles.scroll}><table>
            <thead><tr><th>Project / Model</th><th>RPM</th><th>TPM giữ chỗ</th><th>RPD</th><th>Hàng chờ</th><th>Xác minh</th></tr></thead>
            <tbody>{snapshot.models.map(model => <tr key={`${model.project}/${model.model}`}>
              <td>{projectLabel(model.project)}<br />{model.model}</td>
              <td>{count(model.rpm)} / {count(model.rpm_limit)}</td>
              <td>{count(model.tpm_reserved)} / {count(model.tpm_limit)}</td>
              <td>{count(model.rpd)} / {count(model.rpd_limit)}</td>
              <td>{model.queue_depth}</td>
              <td>{model.quota_state === "LOCAL_CAP" ? "Trần cục bộ" :
                model.quota_state === "VERIFIED" ? "Đã xác nhận" : "Hết hạn"}<br />
                <small>{model.cooldown_reason ?? (model.expires_at === null ? "Quota Google chưa xác minh" : dateTime(model.expires_at))}</small></td>
            </tr>)}</tbody>
          </table></div>
          <details>
            <summary>Ghi hạn mức đã kiểm tra trong AI Studio</summary>
            <form className={styles.grid} onSubmit={setQuota}>
              <label>Số Project Google Cloud<input name="project" required pattern="[0-9]{1,24}" /></label>
              <label>Model chính xác<input name="model" required /></label>
              <label>Thời điểm đọc hạn mức<input name="observed_at" type="datetime-local" required /></label>
              <label>Mã tham chiếu tại AI Studio<input name="evidence_ref" required maxLength={120} /></label>
              {["rpm", "tpm", "rpd"].map(metric => <label key={`provider_${metric}`}>
                {metric.toUpperCase()} do Google cấp{metric === "rpd" ? " (trống nếu không giới hạn)" : ""}
                <input name={`provider_${metric}`} type="number" min={1} required={metric !== "rpd"} />
              </label>)}
              {["rpm", "tpm", "rpd"].map(metric => <label key={metric}>
                Trần {metric.toUpperCase()} dùng ở FinResolve<input name={metric} type="number" min={1} required />
              </label>)}
              <label>Độ khó tối đa<select name="max_difficulty" defaultValue="2"><option value="1">Thường</option><option value="2">Phức tạp</option><option value="3">Chuyên sâu</option></select></label>
              <fieldset><legend>Loại tác vụ</legend>{taskTypes.map(task => <label className={styles.inline} key={task}>
                <input name="tasks" value={task} defaultChecked type="checkbox" />{task}
              </label>)}</fieldset>
              <label>Giá input USD / triệu token<input name="input_rate" type="number" min="0" step="any" /></label>
              <label>Giá output USD / triệu token<input name="output_rate" type="number" min="0" step="any" /></label>
              <label>Giá cached input USD / triệu token<input name="cached_rate" type="number" min="0" step="any" /></label>
              <button type="submit" disabled={busy}>Lưu hạn mức</button>
            </form>
          </details>
        </section>
        <section>
          <h2>Request và chi phí ước tính</h2>
          <div className={styles.scroll}><table>
            <thead><tr><th>Tài khoản / Model</th><th>Loại</th><th>Request / Lỗi</th><th>429 / 503</th><th>Input / Output / Thinking</th><th>Trung bình</th><th>Paid Tier USD</th></tr></thead>
            <tbody>{snapshot.usage.map(row => <tr key={`${row.account_id}/${row.model}/${row.kind}`}>
              <td>{snapshot.accounts.find(account => account.id === row.account_id)?.label ?? row.project}<br />{row.model}</td>
              <td>{row.kind}</td><td>{row.requests} / {row.errors}</td><td>{row.http_429} / {row.http_503}</td>
              <td>{count(row.input_tokens)} / {count(row.output_tokens)} / {count(row.thinking_tokens)}</td>
              <td>{row.avg_latency_ms === null ? "—" : `${Math.round(row.avg_latency_ms)} ms`}</td>
              <td>{row.paid_estimate_usd ?? "—"}<br /><small>{row.priced_requests} request có giá</small></td>
            </tr>)}</tbody>
          </table></div>
          {snapshot.usage.length === 0 && <p>Chưa có request trong khoảng thời gian này.</p>}
        </section>
        <section>
          <h2>Chi phí từ Cloud Billing</h2>
          {!snapshot.actual_billing.length ? <p>Chưa nhập dữ liệu đối soát.</p> :
            <div className={styles.scroll}><table>
              <thead><tr><th>Project</th><th>Tháng hóa đơn</th><th>Chi phí sau tín dụng</th></tr></thead>
              <tbody>{snapshot.actual_billing.map(row => <tr key={`${row.project}/${row.invoice_month}`}>
                <td>{row.project}</td><td>{row.invoice_month}</td><td>{row.net_cost} {row.currency}</td>
              </tr>)}</tbody>
            </table></div>}
        </section>
      </>}
    </main>
  );
}
