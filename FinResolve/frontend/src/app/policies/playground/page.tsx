import Link from "next/link";
import { notFound } from "next/navigation";
import { panel, PolicyCard } from "@/components/policies/PolicyCards";
import { policyLabel, type PlaygroundResult } from "@/lib/policy-center";
import { fetchPolicy, fetchPolicyMeta, scalar, type Search } from "@/lib/policy-center-server";

const scenarioLabels: Record<string, string> = {
  "momo-pending": "MoMo 7002 · Đang xử lý",
  "momo-capture": "MoMo 9000 · Chờ thu tiền",
  "return-v1": "Đổi trả · Mua trước mốc",
  "return-v2": "Đổi trả · Mua sau mốc",
  "lazada-conflict": "Lazada · Hai mốc hoàn tiền",
};

export default async function PlaygroundPage({ searchParams }: { searchParams: Promise<Search> }) {
  const meta = await fetchPolicyMeta();
  if (!meta) throw new Error("Policy scenarios unavailable");
  const selected = scalar(await searchParams, "scenario") || meta.scenarios[0];
  if (!meta.scenarios.includes(selected)) notFound();
  const result = await fetchPolicy<PlaygroundResult>(`policy-playground/${selected}`);
  if (!result) notFound();
  return (
    <>
      <h1 className="text-3xl font-bold sm:text-4xl">Mô phỏng tra cứu chính sách</h1>
      <p className="text-slate-700">Dữ liệu giả lập do FinResolve chuẩn bị. Tra cứu dùng chung snapshot P0 của Agent và không thực hiện giao dịch.</p>
      <nav aria-label="Chọn tình huống" className="flex flex-wrap gap-2">
        {meta.scenarios.map((scenario) => (
          <Link key={scenario} prefetch={false} href={`/policies/playground?scenario=${scenario}`}
            aria-current={selected === scenario ? "page" : undefined}
            className={`rounded-lg border border-blue-100 px-3 py-2 text-sm font-semibold ${selected === scenario ? "bg-blue-800 text-white" : "bg-white text-blue-800"}`}>
            {scenarioLabels[scenario] ?? scenario}
          </Link>
        ))}
      </nav>
      <div className="grid gap-4 md:grid-cols-2">
        <section className={`${panel} space-y-3`}>
          <h2 className="text-lg font-bold">Dữ kiện mô phỏng</h2>
          <p className="break-words text-sm">{result.input.operation} · {result.input.profile}</p>
          <dl className="space-y-2 text-sm">
            {Object.entries(result.input.facts).map(([name, value]) => (
              <div key={name} className="flex flex-wrap gap-2"><dt className="text-slate-600">{name}</dt><dd className="font-semibold">{String(value)}</dd></div>
            ))}
          </dl>
        </section>
        <section className={`${panel} space-y-3`}>
          <h2 className="text-lg font-bold">Kết quả tra cứu</h2>
          <p>{policyLabel(result.status)}</p>
          {result.recommendation && <p className="font-semibold text-blue-900">{policyLabel(result.recommendation)}</p>}
          {result.missing_context.length > 0 && <p className="break-words text-sm">Còn thiếu {result.missing_context.join(", ")}</p>}
          <p className="break-all text-xs text-slate-600">Snapshot {result.revision}</p>
          <p className="break-all text-xs text-slate-600">Revision tra cứu {result.activation_revision}</p>
        </section>
      </div>
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {result.items.map((item) => (
          <div key={item.ref} className="space-y-2">
            <p className="text-sm font-semibold text-blue-900">{policyLabel(item.lane)}</p>
            <PolicyCard policy={item}/>
            {item.missing_context.length > 0 && <p className="break-words text-xs text-slate-700">Điều kiện còn thiếu {item.missing_context.join(", ")}</p>}
          </div>
        ))}
      </div>
    </>
  );
}
