import { describeAdaptiveReceipt } from "@/lib/adaptive-receipt";
import type { JsonObject } from "@/lib/api";

export function AdaptiveReceipt({ payload, timestamp }: { payload: JsonObject; timestamp: string }) {
  const receipt = describeAdaptiveReceipt(payload);
  return (
    <section className="min-w-0 space-y-2 text-xs leading-relaxed" aria-label="Bản ghi điều phối">
      <p><strong>{receipt.stop}</strong> · <time dateTime={timestamp}>{new Date(timestamp).toLocaleString("vi-VN")}</time></p>
      {receipt.reasoning && <p>Suy luận · {receipt.reasoning}</p>}
      {receipt.missingEvidence && (receipt.missingFacts.length > 0
        ? <ul className="list-disc pl-5" aria-label="Thông tin cần bổ sung">{receipt.missingFacts.map((fact) => <li key={fact}>{fact}</li>)}</ul>
        : <p>Bản ghi chưa cung cấp chi tiết có thể hiển thị về bằng chứng còn thiếu.</p>)}
      <p>Lượt đọc logic · {receipt.logicalReads ?? "—"} · Lượt đọc nguồn · {receipt.physicalReads ?? "—"} · Lượt gọi mô hình · {receipt.modelCalls ?? "—"}</p>
      {receipt.plan.length > 0 && <>
        <p><strong>Kế hoạch tại thời điểm ghi nhận</strong> · Xem kết quả thực thi và kiểm chứng ở bản ghi riêng.</p>
        <ol className="list-decimal space-y-1 pl-5">
          {receipt.plan.map(({ key, label, description }) => <li key={key}>{label} · {description}</li>)}
        </ol>
      </>}
    </section>
  );
}
