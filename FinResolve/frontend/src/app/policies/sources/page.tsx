import Link from "next/link";
import { field, panel, SourceCard } from "@/components/policies/PolicyCards";
import { policyLabel, type PolicySource } from "@/lib/policy-center";
import { fetchPolicy, scalar, type Search } from "@/lib/policy-center-server";

export default async function SourcesPage({ searchParams }: { searchParams: Promise<Search> }) {
  const query = await searchParams;
  const snapshot = scalar(query, "snapshot") === "candidate" ? "candidate" : "active";
  const sources = await fetchPolicy<{ items: PolicySource[] }>("policy-sources", new URLSearchParams({ snapshot }));
  if (!sources) throw new Error("Policy sources unavailable");
  const issuer = scalar(query, "issuer");
  const sourceType = scalar(query, "type");
  const visible = sources.items.filter((source) =>
    (!issuer || source.issuer === issuer) && (!sourceType || source.source_type === sourceType));
  return (
    <>
      <h1 className="text-3xl font-bold sm:text-4xl">Danh mục nguồn</h1>
      <p className="text-slate-700">{sources.items.length} nguồn thuộc {snapshot === "candidate" ? "bản xem trước V2" : "snapshot P0"}. Ngày ghi nhận và trạng thái truy xuất được liệt kê theo từng nguồn.</p>
      <Link prefetch={false} className="inline-block text-sm font-semibold text-blue-800 underline"
        href={snapshot === "candidate" ? "/policies/sources" : "/policies/sources?snapshot=candidate"}>
        {snapshot === "candidate" ? "Xem nguồn P0" : "Xem nguồn ứng viên V2"}
      </Link>
      <form action="/policies/sources" method="get" className={`${panel} flex flex-wrap items-end gap-4`}>
        <input name="snapshot" type="hidden" value={snapshot}/>
        <label className="grid gap-1 text-sm">Đơn vị phát hành
          <select name="issuer" defaultValue={issuer} className={field}>
            <option value="">Tất cả</option>
            {[...new Set(sources.items.map((source) => source.issuer))].sort().map((option) =>
              <option key={option} value={option}>{policyLabel(option)}</option>)}
          </select>
        </label>
        <label className="grid gap-1 text-sm">Loại tài liệu
          <select name="type" defaultValue={sourceType} className={field}>
            <option value="">Tất cả</option>
            {[...new Set(sources.items.flatMap((source) => source.source_type ?? []))].sort().map((option) =>
              <option key={option} value={option}>{policyLabel(option)}</option>)}
          </select>
        </label>
        <button className="rounded-lg bg-blue-800 px-4 py-2 text-sm font-semibold text-white">Lọc nguồn</button>
      </form>
      {visible.length === 0 && <p className={panel}>Không có nguồn phù hợp với bộ lọc.</p>}
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {visible.map((source) => <SourceCard key={source.source_id} source={source} snapshot={snapshot}/>)}
      </div>
    </>
  );
}
