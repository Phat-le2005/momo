type PolicySource = {
  source_id: string;
  title: string;
  issuer: string;
  locator: string;
  url: string | null;
};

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
};

export type PolicyLookupTrace = {
  scope: Record<string, string | boolean | null>;
  applicability_status: string;
  missing_context: string[];
  recommendation: string | null;
  consulted_refs: string[];
  hits: PolicyHit[];
};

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
      {lookup.recommendation && (
        <p className="mt-1 font-medium text-sky-950">
          {labels[lookup.recommendation] ?? lookup.recommendation}
        </p>
      )}
      {lookup.missing_context.length > 0 && (
        <p className="mt-1 text-slate-700">Còn thiếu {lookup.missing_context.join(", ")}</p>
      )}
      <ul className="mt-2 space-y-2">
        {lookup.hits.map((hit) => (
          <li key={hit.ref} className="rounded border border-sky-100 bg-white p-2">
            <p className="font-medium text-slate-900">{hit.title}</p>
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
            <p className="mt-1 text-slate-700">{hit.source_summary} {hit.guidance}</p>
            <ul className="mt-1 space-y-0.5">
              {hit.source_refs.map((source) => (
                <li key={source.source_id}>
                  {source.url?.startsWith("https://") ? (
                    <a className="font-medium text-sky-800 underline" href={source.url}
                      target="_blank" rel="noopener noreferrer">{source.title}</a>
                  ) : source.title}
                  {" · "}{source.issuer} · {source.locator}
                </li>
              ))}
            </ul>
          </li>
        ))}
      </ul>
      <p className="mt-2 text-slate-600">
        Căn cứ ở đây chỉ dùng cho điều tra. Xem kết quả kiểm quyền và thực thi trong nhật ký hành động.
      </p>
    </details>
  );
}
