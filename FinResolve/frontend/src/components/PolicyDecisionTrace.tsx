import Link from "next/link";
import { PolicySourceLabel } from "@/components/policies/PolicySourceLabel";
import { policyHref, type PolicySource } from "@/lib/policy-center";

type PolicyHit = {
  ref: string;
  title: string;
  lane: string;
  validity: string;
  observed_as_of: string;
  observed_version_labels: string[];
  effective_from: string | null;
  effective_to_exclusive: string | null;
  temporal_anchor: string;
  guidance: string;
  source_summary: string;
  source_refs: PolicySource[];
  missing_context: string[];
  public_detail?: boolean;
};

export type PolicyLookupTrace = {
  revision?: string;
  activation_revision?: string | null;
  scope: Record<string, string | boolean | null>;
  applicability_status: string;
  missing_context: string[];
  recommendation: string | null;
  consulted_refs: string[];
  hits: PolicyHit[];
};

export type ScopedPolicyTrace = { run_id: string; lookup: PolicyLookupTrace; cited: string[] };

export function selectPolicyTrace(
  events: { kind: string; payload: Record<string, unknown> }[],
  run: unknown,
  epoch: unknown,
): ScopedPolicyTrace | null {
  if (typeof run !== "string" || !run || typeof epoch !== "number") return null;
  const scoped = events.filter(({ payload }) => payload.run_id === run && payload.world_epoch === epoch);
  const read = scoped.findLast(({ kind, payload }) => kind === "TOOL_READ_COMPLETED" &&
    payload.tool_name === "get_policy" && payload.status === "OK" && payload.policy_lookup);
  const lookup = read?.payload.policy_lookup as PolicyLookupTrace | undefined;
  if (!lookup || !Array.isArray(lookup.hits)) return null;
  const retrieved = new Set(lookup.hits.map((hit) => hit.ref));
  const cited = scoped.filter(({ kind }) => kind === "AI_PLAN_GENERATED")
    .flatMap(({ payload }) => Array.isArray(payload.cited_policy_refs)
      ? payload.cited_policy_refs.filter((ref): ref is string => typeof ref === "string" && retrieved.has(ref))
      : []);
  return { run_id: run, lookup, cited };
}

const labels: Record<string, string> = {
  APPLICABLE: "Phù hợp phạm vi · tham khảo",
  CONFLICT: "Nguồn mâu thuẫn",
  GUIDANCE_ONLY: "Hướng dẫn tham khảo",
  NO_MATCH: "Chưa tìm thấy chính sách phù hợp",
  NEEDS_CONTEXT: "Cần thêm ngữ cảnh",
  OBSERVATION_ONLY: "Ghi nhận nội bộ",
  REFERENCE_ONLY: "Tham chiếu mô phỏng",
  REVIEW_CONFLICT: "Đối chiếu phiên bản và xác nhận với đơn vị phụ trách",
  REVIEW_SIGNED_IPN: "Chuyển đối soát để kiểm tra IPN đã xác thực",
  WAIT_CAPTURE_EVIDENCE: "Chờ bằng chứng thu tiền",
  WAIT_OBSERVATION: "Chờ trạng thái xác thực cuối cùng",
  WITHIN_SYNTHETIC_WINDOW: "Trong thời hạn đổi trả mô phỏng",
  REVIEW_SYNTHETIC_WINDOW: "Xem xét ngoại lệ cho thời hạn đổi trả mô phỏng",
};

export function PolicyDecisionTrace({
  lookup,
  cited,
}: {
  lookup: PolicyLookupTrace;
  cited: string[];
}) {
  const scope = [
    lookup.scope.payment_provider,
    lookup.scope.commerce_platform,
    lookup.scope.product,
    lookup.scope.actor,
    lookup.scope.operation,
    lookup.scope.environment,
  ].filter(Boolean);

  return (
    <details className="rounded-lg border border-sky-200 bg-sky-50/60 px-3 py-2">
      <summary className="cursor-pointer font-semibold text-sky-950">
        Căn cứ chính sách · {labels[lookup.applicability_status] ?? lookup.applicability_status}
      </summary>
      <p className="mt-2 text-slate-700">
        {scope.length > 0 ? scope.join(" · ") : "Phạm vi chưa xác định"}
      </p>
      {lookup.activation_revision && <p className="break-all text-slate-600">Revision tra cứu {lookup.activation_revision}</p>}
      {!lookup.activation_revision && <p className="text-slate-600">Tra cứu lịch sử. Xem trạng thái hiệu chỉnh trong chi tiết phiên bản.</p>}
      {lookup.recommendation && (
        <p className="mt-1 font-medium text-sky-950">
          {labels[lookup.recommendation] ?? lookup.recommendation}
        </p>
      )}
      {lookup.missing_context.length > 0 && (
        <p className="mt-1 text-slate-700">Còn thiếu {lookup.missing_context.join(", ")}</p>
      )}
      <ul className="mt-2 space-y-2">
        {lookup.hits.map((hit) => {
          const href = hit.public_detail ? policyHref(hit.ref, lookup.revision) : null;
          return (
          <li key={hit.ref} className="rounded border border-sky-100 bg-white p-2">
            <p className="font-medium text-slate-900">
              {href ? <Link prefetch={false} className="text-blue-800 underline" href={href}>{hit.title}</Link> : hit.title}
            </p>
            <p className="text-slate-600">
              {labels[hit.lane] ?? hit.lane} · {hit.validity} · {hit.ref} · ghi nhận {hit.observed_as_of}
            </p>
            {hit.effective_from && (
              <p className="text-slate-600">
                Hiệu lực từ {hit.effective_from}
                {hit.effective_to_exclusive && ` đến trước ${hit.effective_to_exclusive}`}
                {" · "}{hit.temporal_anchor}
              </p>
            )}
            {hit.observed_version_labels.length > 0 && (
              <p className="text-slate-600">Phiên bản quan sát được {hit.observed_version_labels.join(", ")}</p>
            )}
            <p className="text-slate-700">
              {cited.includes(hit.ref) ? "Agent đã dẫn" : "Đã tra cứu"}
              {lookup.consulted_refs.includes(hit.ref) && " · Đã dùng để chọn bước đọc hoặc xem xét"}
            </p>
            <p className="mt-1 text-slate-700"><strong>Diễn giải nguồn.</strong> {hit.source_summary}</p>
            <p className="mt-1 text-slate-700"><strong>Tham khảo của FinResolve.</strong> {hit.guidance}</p>
            <ul className="mt-1 space-y-0.5">
              {hit.source_refs.map((source) => (
                <li key={source.source_id}>
                  <PolicySourceLabel source={source}/>
                  {source.supported_claim && <p>{source.supported_claim}</p>}
                  {source.limitations && <p className="text-slate-600">{source.limitations}</p>}
                </li>
              ))}
            </ul>
          </li>
          );
        })}
      </ul>
      <p className="mt-2 text-slate-600">
        Căn cứ ở đây chỉ dùng cho điều tra. Xem kết quả kiểm quyền và thực thi trong nhật ký hành động.
      </p>
    </details>
  );
}
