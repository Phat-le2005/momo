"use client";

import { useState } from "react";
import { workflowRequest } from "@/lib/case-workflow-api";

type CaseMemory = {
  shared_enabled: boolean;
  persistent_enabled: boolean;
  runs: Array<{
    run_id: string;
    execution_mode: string;
    version: number;
    status: string;
    checkpoints: Array<{
      role: string;
      step_number: number;
      status: string;
      evidence_refs: string[];
    }>;
  }>;
  verified_history_advisory: Array<{
    case_id: string;
    similarity: number;
    outcome: string;
  }>;
};

export function CaseMemoryPanel({ token, caseId }: { token: string; caseId: string }) {
  const [data, setData] = useState<CaseMemory | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const load = async () => {
    setLoading(true);
    setError("");
    try {
      setData(await workflowRequest<CaseMemory>(token, `/cases/${encodeURIComponent(caseId)}/memory`));
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "Không đọc được bộ nhớ hồ sơ.");
    } finally {
      setLoading(false);
    }
  };

  return (
    <details className="rounded-xl border border-slate-200 p-3" onToggle={(event) => {
      if (event.currentTarget.open && !data && !loading) void load();
    }}>
      <summary className="cursor-pointer text-sm font-semibold">Bộ nhớ hồ sơ</summary>
      {loading && <p className="mt-2 text-sm" role="status">Đang đọc bộ nhớ…</p>}
      {error && <p className="mt-2 text-sm text-red-700" role="alert">{error}</p>}
      {data && <div className="mt-3 space-y-3 text-sm">
        <div>
          <h4 className="font-semibold">Checkpoint của lượt xử lý</h4>
          {data.runs.length === 0 && <p>{data.shared_enabled ? "Chưa có checkpoint." : "Bộ nhớ chia sẻ đang tắt."}</p>}
          <ul className="mt-1 space-y-2">
            {data.runs.map(run => <li key={run.run_id} className="break-words">
              <strong>{run.run_id}</strong> · {run.execution_mode} · v{run.version} · {run.status}
              <ul className="pl-4 text-slate-600">
                {run.checkpoints.map(checkpoint => <li key={`${checkpoint.role}:${checkpoint.step_number}`}>
                  {checkpoint.role}{checkpoint.step_number > 0 ? ` · bước ${checkpoint.step_number}` : ""} · {checkpoint.status}
                  {checkpoint.evidence_refs.length > 0 ? ` · ${checkpoint.evidence_refs.join(", ")}` : ""}
                </li>)}
              </ul>
            </li>)}
          </ul>
        </div>
        <div>
          <h4 className="font-semibold">Ca đã kiểm chứng từng gặp</h4>
          <p className="text-slate-600">Dùng để tham khảo. Kiểm chứng ca hiện tại dựa trên dữ liệu nguồn của chính ca đó.</p>
          {data.verified_history_advisory.length === 0 && <p>{data.persistent_enabled ? "Chưa có ca phù hợp." : "Bộ nhớ dài hạn đang tắt."}</p>}
          <ul className="mt-1">
            {data.verified_history_advisory.map(hit => <li key={`${hit.case_id}:${hit.outcome}`}>{hit.case_id} · Tương đồng {Math.round(hit.similarity * 100)}% · {hit.outcome}</li>)}
          </ul>
        </div>
        <button type="button" disabled={loading} className="text-blue-700 underline" onClick={() => void load()}>Làm mới bộ nhớ</button>
      </div>}
    </details>
  );
}
