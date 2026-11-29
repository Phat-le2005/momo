import Link from "next/link";
import { field, panel, PolicyCard } from "@/components/policies/PolicyCards";
import { policyLabel, type PolicyRow } from "@/lib/policy-center";
import { fetchPolicy, fetchPolicyMeta, scalar, type Search } from "@/lib/policy-center-server";

type Listing = { items: PolicyRow[]; total: number; page: number; page_size: number };

export default async function PoliciesPage({ searchParams }: { searchParams: Promise<Search> }) {
  const query = await searchParams;
  const snapshot = scalar(query, "snapshot") === "candidate" ? "candidate" : "active";
  const filters = {
    q: scalar(query, "q").slice(0, 160),
    pack: scalar(query, "pack").slice(0, 32),
    topic: scalar(query, "topic").slice(0, 60),
    status: scalar(query, "status").slice(0, 60),
    source_type: scalar(query, "source_type").slice(0, 40),
  };
  const requestedPage = scalar(query, "page");
  const page = /^[1-9]\d?$/.test(requestedPage) ? requestedPage : "1";
  const params = new URLSearchParams({ ...filters, page, snapshot });
  const [meta, listing] = await Promise.all([
    fetchPolicyMeta(), fetchPolicy<Listing>("policies", params),
  ]);
  if (!meta || !listing) throw new Error("Public policy catalog unavailable");
  const counts = meta[snapshot];
  const lastPage = Math.max(1, Math.ceil(listing.total / listing.page_size));
  const pageHref = (next: number) => `/policies?${new URLSearchParams({ ...filters, page: String(next), snapshot })}`;
  const packs = Object.keys(counts.packs).sort((a, b) => Number(b === "MOMO") - Number(a === "MOMO") || a.localeCompare(b));

  return (
    <>
      <section className="rounded-3xl border border-blue-100 bg-linear-to-br from-[#e4efff] via-white to-[#eaf8ff] p-6 sm:p-10">
        <h1 className="text-3xl font-bold tracking-tight sm:text-5xl">Chính sách &amp; tri thức</h1>
        <p className="mt-4 max-w-2xl text-sm leading-relaxed text-slate-700 sm:text-base">
          Tra cứu tài liệu MoMo và các nguồn thanh toán, thương mại theo phạm vi, nguồn và phiên bản.
          Các bản ghi phục vụ nghiên cứu và điều tra. Phê duyệt giao dịch được kiểm tra riêng.
        </p>
        <dl className="mt-6 grid grid-cols-2 gap-4 sm:grid-cols-4">
          {[[counts.records, "Bản ghi"], [counts.unique_ids, "Mã chính sách"], [counts.sources, "Nguồn"], [counts.owner_approved, "Owner đã duyệt"]].map(([value, label]) => (
            <div key={label} className="rounded-xl border border-blue-100 bg-white/80 p-3">
              <dt className="text-xs text-slate-700">{label}</dt>
              <dd className="mt-1 text-2xl font-bold text-blue-900">{value}</dd>
            </div>
          ))}
        </dl>
      </section>
      {snapshot === "candidate" && (
        <p className="rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-950">
          Bản xem trước V2 có {meta.candidate_changes} bản thêm hoặc hiệu chỉnh chờ duyệt.
          Agent và mô phỏng đang dùng snapshot P0.
        </p>
      )}
      <p className="break-words text-sm text-slate-700">
        Agent tra cứu {meta.active.advisory_records} bản ghi P0. {meta.active.records - meta.active.advisory_records} bản ghi cần hiệu chỉnh chỉ còn trong lịch sử.
      </p>
      {counts.packs.MOMO > 0 && (
        <Link prefetch={false} href={`/policies?snapshot=${snapshot}&pack=MOMO`}
          aria-current={filters.pack === "MOMO" ? "page" : undefined}
          className="inline-flex rounded-lg border border-blue-200 bg-white px-4 py-2 text-sm font-semibold text-blue-800">
          MoMo · {counts.packs.MOMO} bản ghi
        </Link>
      )}
      <details className={`${panel} text-sm`}>
        <summary className="cursor-pointer font-semibold">Tổng quan đối chiếu nghiên cứu</summary>
        <p className="mt-3 break-all">Snapshot {counts.revision}</p>
        <p className="break-all">Revision sử dụng cho tra cứu {meta.activation_revision}</p>
        <ul className="mt-3 grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
          {Object.entries(counts.review_statuses).map(([status, total]) => (
            <li key={status}>
              <Link prefetch={false} href={`/policies?${new URLSearchParams({ snapshot, status })}`}
                className="text-blue-800 underline underline-offset-4">{policyLabel(status)} · {total}</Link>
            </li>
          ))}
        </ul>
      </details>
      <form action="/policies" method="get" className={`${panel} grid gap-4 sm:grid-cols-2 lg:grid-cols-3`}>
        <label className="grid min-w-0 gap-1 text-sm">Tìm chính sách
          <input name="q" defaultValue={filters.q} maxLength={160} placeholder="Ví dụ hoàn tiền thẻ ATM" className={field}/>
        </label>
        {([
          ["pack", "Nhóm chính sách", packs],
          ["topic", "Chủ đề", counts.topics],
          ["status", "Trạng thái đối chiếu", Object.keys(counts.review_statuses)],
          ["source_type", "Loại nguồn", counts.source_types.filter((value) => value !== "LAW_METADATA")],
        ] as [keyof typeof filters, string, string[]][]).map(([name, label, options]) => (
          <label key={name} className="grid min-w-0 gap-1 text-sm">{label}
            <select name={name} defaultValue={filters[name]} className={field}>
              <option value="">Tất cả</option>
              {options.map((option) => <option key={option} value={option}>{policyLabel(option)}</option>)}
            </select>
          </label>
        ))}
        <label className="grid min-w-0 gap-1 text-sm">Bộ dữ liệu
          <select name="snapshot" defaultValue={snapshot} className={field}>
            <option value="active">P0 · Agent đang tham chiếu</option>
            <option value="candidate">V2 · Ứng viên chờ duyệt</option>
          </select>
        </label>
        <div className="flex flex-wrap items-center gap-4">
          <button className="rounded-lg bg-blue-800 px-4 py-2 text-sm font-semibold text-white">Tra cứu</button>
          <Link href="/policies" className="text-sm font-semibold text-blue-800 underline">Xóa bộ lọc</Link>
        </div>
      </form>
      <p role="status" className="text-sm text-slate-700">{listing.total} kết quả nghiên cứu</p>
      {listing.items.length ? (
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {listing.items.map((policy) => <PolicyCard key={policy.ref} policy={policy}/>)}
        </div>
      ) : <p className={panel}>Không có bản ghi ở trang này. Hãy thử từ khóa hoặc bộ lọc khác.</p>}
      {(lastPage > 1 || listing.page > 1) && (
        <nav aria-label="Phân trang kết quả" className="flex flex-wrap items-center gap-4 text-sm">
          {listing.page > 1 && <Link prefetch={false} href={pageHref(listing.page - 1)} className="font-semibold text-blue-800 underline">Trang trước</Link>}
          <span>Trang {listing.page} / {lastPage}</span>
          {listing.page < lastPage && <Link prefetch={false} href={pageHref(listing.page + 1)} className="font-semibold text-blue-800 underline">Trang sau</Link>}
        </nav>
      )}
    </>
  );
}
