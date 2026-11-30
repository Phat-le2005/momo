import { notFound } from "next/navigation";

export const dynamic = "force-dynamic";

type Payment = {
  order_id: string;
  credential_scope: string;
  authority_verified: boolean;
  demo_query_verified: boolean;
  status: string;
  amount_vnd: number;
};

async function readDemoPayment(id: string, key: string) {
  const headers = {
    "X-Commerce-Service-Key": key,
    "X-Merchant-Id": "MERCHANT_FINSHOP_01",
    "X-Commerce-Session-Id": "CSESS_FINSHOP_DEFAULT_01",
    "X-World-Epoch": "1",
  };
  async function read<T>(path: string): Promise<T | null> {
    const response = await fetch(`http://commerce-api:8100/api/v1/service/${path}`, {
      headers,
      method: "GET",
      redirect: "error",
      cache: "no-store",
      signal: AbortSignal.timeout(3000),
    });
    return response.ok ? response.json() : null;
  }
  try {
    const payment = await read<Payment>(`payments/${id}`);
    if (
      payment?.credential_scope !== "SHARED_SANDBOX" ||
      payment.authority_verified !== false ||
      !/^ORD-[A-F0-9]{10}$/.test(payment.order_id)
    ) return null;
    const [order, attempts] = await Promise.all([
      read<{ status: string }>(`orders/${payment.order_id}`),
      read<{ id: string; actor: string; credential_scope: string }[]>(`payments/${id}/queries`),
    ]);
    if (!order || !attempts) return null;
    return { payment, order, attempts: attempts.filter(row => row.credential_scope === "SHARED_SANDBOX") };
  } catch {
    return null;
  }
}

export default async function SharedSandboxPage({
  searchParams,
}: {
  searchParams: Promise<{ payment?: string | string[] }>;
}) {
  const key = process.env.FINRESOLVE_SHARED_DEMO_READ_KEY;
  if (!key) notFound();
  const { payment: id } = await searchParams;
  const valid = typeof id === "string" && /^PAY-[A-F0-9]{12}$/.test(id);
  const result = valid ? await readDemoPayment(id, key) : null;

  return (
    <main className="mx-auto max-w-xl space-y-5 p-6">
      <h1 className="text-2xl font-bold">ZaloPay Shared Sandbox</h1>
      <p>FinResolve đọc dữ liệu từ FinShop demo. Giao dịch thử nghiệm, không có thẩm quyền tài chính.</p>
      <form method="get" className="flex flex-wrap items-end gap-3">
        <label className="grid gap-1">
          Mã thanh toán FinShop
          <input name="payment" defaultValue={valid ? id : ""} className="rounded border px-2 py-1" required />
        </label>
        <button className="rounded border px-3 py-1">Xem bằng chứng</button>
      </form>
      {id && !result && <p role="status">Không tìm thấy thanh toán trong phạm vi demo.</p>}
      {result && (
        <section className="space-y-2 rounded border p-4" aria-label="Bằng chứng thanh toán demo">
          <p>{result.payment.demo_query_verified ? "Đã xác nhận bằng Query (demo)" : "Chưa có Query xác nhận"}</p>
          <p>Thanh toán · {result.payment.status} · {result.payment.amount_vnd.toLocaleString("vi-VN")} VND</p>
          <p>Đơn hàng · {result.order.status}</p>
          <ul>{result.attempts.map(row => <li key={row.id}>{row.actor}</li>)}</ul>
        </section>
      )}
    </main>
  );
}
