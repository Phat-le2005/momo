import Link from "next/link";
import { notFound } from "next/navigation";
import { PolicyCard, SourceCard } from "@/components/policies/PolicyCards";
import type { PolicyRow, PolicySource } from "@/lib/policy-center";
import { fetchPolicy, scalar, type Search } from "@/lib/policy-center-server";

export default async function SourcePage({ params, searchParams }: {
  params: Promise<{ sourceId: string }>;
  searchParams: Promise<Search>;
}) {
  const { sourceId } = await params;
  const snapshot = scalar(await searchParams, "snapshot") === "candidate" ? "candidate" : "active";
  if (!/^[A-Z][0-9]{2}$/.test(sourceId)) notFound();
  const source = await fetchPolicy<PolicySource & { policies: PolicyRow[] }>(
    `policy-sources/${sourceId}`, new URLSearchParams({ snapshot }),
  );
  if (!source) notFound();
  return (
    <>
      <Link href={`/policies/sources?snapshot=${snapshot}`} className="text-sm font-semibold text-blue-800 underline">Danh mục nguồn</Link>
      <h1 className="text-3xl font-bold">{source.title}</h1>
      <SourceCard source={source} snapshot={snapshot}/>
      <h2 className="text-xl font-bold">Bản ghi tham chiếu</h2>
      {source.policies.length === 0 && <p>Chưa có bản ghi chính sách sử dụng nguồn này.</p>}
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {source.policies.map((policy) => <PolicyCard key={policy.ref} policy={policy}/>)}
      </div>
    </>
  );
}
