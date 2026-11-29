import Link from "next/link";
import { notFound } from "next/navigation";
import { CopyPolicyLink } from "@/components/policies/CopyPolicyLink";
import { panel, PolicyCard, SourceCard } from "@/components/policies/PolicyCards";
import { policyHref, policyLabel, type PolicyDetail } from "@/lib/policy-center";
import { fetchPolicy, scalar, type Search } from "@/lib/policy-center-server";

export default async function PolicyPage({ params, searchParams }: {
  params: Promise<{ policyId: string; version: string }>;
  searchParams: Promise<Search>;
}) {
  const { policyId, version } = await params;
  const query = await searchParams;
  const revision = scalar(query, "revision");
  const snapshot = scalar(query, "snapshot") === "candidate" ? "candidate" : "active";
  if (!/^[A-Z0-9][A-Z0-9-]{1,79}$/.test(policyId) || !/^[a-z0-9][a-z0-9.-]{1,39}$/.test(version)
    || (revision && !/^[a-f0-9]{64}$/.test(revision))) notFound();
  const search = new URLSearchParams({ snapshot });
  if (revision) search.set("revision", revision);
  const policy = await fetchPolicy<PolicyDetail>(`policies/${policyId}/versions/${version}`, search);
  if (!policy) notFound();
  const temporal = policy.temporal;

  return (
    <>
      <nav aria-label="Đường dẫn" className="text-sm"><Link href="/policies" className="font-semibold text-blue-800 underline">Kho chính sách</Link> / {policyLabel(policy.pack)}</nav>
      <header className="space-y-4">
        <p className="text-sm font-semibold text-blue-800">{policyLabel(policy.topic)} · {policyLabel(policy.review_status)}</p>
        <h1 className="max-w-4xl text-3xl font-bold tracking-tight sm:text-4xl">{policy.title}</h1>
        <p className="break-all text-sm text-slate-700">{policy.ref}</p>
        <p className="text-sm text-slate-700">
          {policy.snapshot === "candidate" ? "Ứng viên V2 · " : "Snapshot P0 · "}
          Chờ owner duyệt · {policyLabel(policy.validity)} · Ghi nhận {temporal.observed_as_of}
        </p>
        <CopyPolicyLink/>
      </header>
      {policy.advisory_state === "QUARANTINED" && (
        <p className="rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-950">
          Bản ghi lịch sử đang chờ hiệu chỉnh. Agent và mô phỏng đã loại phiên bản này khỏi tra cứu.
        </p>
      )}
      <div className="grid gap-4 lg:grid-cols-2">
        <section className={`${panel} space-y-3`}><h2 className="text-lg font-bold">Diễn giải từ nguồn</h2><p>{policy.source_summary}</p></section>
        {policy.finresolve_guidance && (
          <section className={`${panel} space-y-3`}><h2 className="text-lg font-bold">Cách FinResolve tham khảo</h2><p>{policy.finresolve_guidance}</p></section>
        )}
      </div>
      <section className={`${panel} space-y-3 text-sm`}>
        <h2 className="text-lg font-bold">Phạm vi, hiệu lực và đối chiếu</h2>
        {policy.scope && <p className="break-words">{[
          policy.scope.payment_provider, policy.scope.commerce_platform, policy.scope.product,
          policy.scope.actor, policy.scope.environment, ...policy.scope.payment_methods, ...policy.scope.operations,
        ].filter(Boolean).join(" · ")}</p>}
        {policy.required_context.length > 0 && <p className="break-words">Cần xác minh {policy.required_context.join(", ")}</p>}
        {temporal.effective_from ? (
          <p>Hiệu lực mô phỏng từ {temporal.effective_from}{temporal.effective_to_exclusive && ` đến trước ${temporal.effective_to_exclusive}`} · Mốc {temporal.anchor}</p>
        ) : <p>Chưa xác nhận ngày hiệu lực hoặc hết hiệu lực từ nguồn.</p>}
        {temporal.observed_version_labels.length > 0 && <p>Phiên bản nguồn từng quan sát {temporal.observed_version_labels.join(" · ")}</p>}
        {Object.keys(policy.parameters).length > 0 && (
          <dl className="grid gap-2 sm:grid-cols-2">
            {Object.entries(policy.parameters).map(([key, value]) => (
              <div key={key} className="break-words rounded-lg bg-slate-50 px-3 py-2">
                <dt className="text-xs text-slate-600">{key}</dt>
                <dd className="font-semibold">{Array.isArray(value) ? value.join(", ") : String(value)}</dd>
              </div>
            ))}
          </dl>
        )}
        <p>{policy.review_finding}</p>
        <p>{policy.review_limits}</p>
        <p className="text-slate-600">Đối chiếu nghiên cứu ngày {policy.review_date}</p>
      </section>
      {policy.comparison.length > 1 && (
        <section className="space-y-4">
          <h2 className="text-xl font-bold">Đối chiếu các nguồn khác nhau</h2>
          <p className="text-sm text-slate-700">Xác minh câu hỏi, thời điểm bắt đầu tính và điều kiện của từng nguồn trước khi áp dụng.</p>
          <div className="grid gap-4 md:grid-cols-2">{policy.comparison.map((item) => <PolicyCard key={item.ref} policy={item}/>)}</div>
        </section>
      )}
      <section id="sources" className="space-y-4">
        <h2 className="text-xl font-bold">Nguồn đối chiếu</h2>
        <div className="grid gap-4 md:grid-cols-2">{policy.sources.map((source) => <SourceCard key={source.source_id} source={source} snapshot={policy.snapshot}/>)}</div>
      </section>
      {policy.history.length > 0 && (
        <section className={`${panel} space-y-3`}>
          <h2 className="text-lg font-bold">Lịch sử phiên bản</h2>
          <ul className="space-y-2 text-sm">{policy.history.map((item) => {
            const href = policyHref(item.ref, item.revision);
            return <li key={item.ref}>{href && <Link prefetch={false} href={href} className="break-all font-semibold text-blue-800 underline">{item.ref}</Link>} · {item.snapshot === "candidate" ? "Ứng viên chờ duyệt" : "P0"}</li>;
          })}</ul>
        </section>
      )}
    </>
  );
}
