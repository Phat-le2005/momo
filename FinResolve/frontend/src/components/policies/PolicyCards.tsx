import Link from "next/link";
import { policyHref, policyLabel, type PolicyRow, type PolicySource, type PolicySnapshot } from "@/lib/policy-center";
import { PolicySourceLabel } from "./PolicySourceLabel";

export const panel = "rounded-2xl border border-blue-100 bg-white p-5 shadow-sm sm:p-6";
export const field = "min-w-0 rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm";

export function PolicyCard({ policy }: { policy: PolicyRow }) {
  const href = policyHref(policy.ref, policy.revision);
  const primary = policy.sources[0];
  const scope = policy.scope && [
    policy.scope.payment_provider, policy.scope.commerce_platform, policy.scope.product,
    ...policy.scope.payment_methods,
  ].filter(Boolean).join(" · ");
  return (
    <article className={`${panel} flex min-w-0 flex-col gap-3`}>
      <p className="text-xs font-semibold text-blue-800">
        {policyLabel(policy.pack)} · {policyLabel(policy.topic)}
      </p>
      <h2 className="text-lg font-bold leading-snug text-slate-950">
        {href ? <Link prefetch={false} href={href} className="hover:text-blue-800 hover:underline">{policy.title}</Link> : policy.title}
      </h2>
      <p className="text-sm leading-relaxed text-slate-700">{policy.source_summary}</p>
      {scope && <p className="break-words text-xs text-slate-600">Phạm vi {scope}</p>}
      <p className="break-all text-xs text-slate-600">{policy.ref}</p>
      <p className="text-xs font-medium text-slate-700">
        {policy.snapshot === "candidate" && "Ứng viên · "}
        {policy.advisory_state === "QUARANTINED" && "Chỉ lưu lịch sử · "}
        {policyLabel(policy.review_status)} · {policyLabel(policy.validity)}
      </p>
      <div className="mt-auto border-t border-blue-100 pt-3 text-xs leading-relaxed text-slate-700">
        Nguồn {" "}<PolicySourceLabel source={primary} snapshot={policy.snapshot}/>
        {policy.sources.length > 1 && href && (
          <Link prefetch={false} href={`${href}#sources`} className="ml-2 font-semibold text-blue-800 underline">
            +{policy.sources.length - 1} nguồn
          </Link>
        )}
      </div>
    </article>
  );
}

export function SourceCard({ source, snapshot }: { source: PolicySource; snapshot: PolicySnapshot }) {
  return (
    <article className={`${panel} space-y-3 text-sm leading-relaxed`}>
      <p className="text-xs font-semibold text-blue-800">
        {source.source_id} · {policyLabel(source.source_type ?? "")}
      </p>
      <h3 className="font-semibold"><PolicySourceLabel source={source} snapshot={snapshot}/></h3>
      {source.supported_claim && <p>{source.supported_claim}</p>}
      <p className="text-slate-700">{policyLabel(source.access_status ?? "")} · Ghi nhận {source.observed_as_of}</p>
      {source.reported_version && <p>Phiên bản nguồn ghi nhận {source.reported_version}</p>}
      {source.limitations && <p className="text-slate-600">{source.limitations}</p>}
      {source.source_type === "LAW_METADATA" && <p>Chưa rà soát toàn văn. Chỉ dùng để tìm văn bản.</p>}
      {typeof source.policy_count === "number" && (
        <Link prefetch={false} href={`/policies/sources/${source.source_id}?snapshot=${snapshot}`}
          className="font-semibold text-blue-800 underline">{source.policy_count} bản ghi tham chiếu</Link>
      )}
    </article>
  );
}
