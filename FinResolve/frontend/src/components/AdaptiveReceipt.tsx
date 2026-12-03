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
      <p>Lượt đọc logic · {receipt.logicalReads ?? "—"} · Lượt đọc nguồn · {receipt.physicalReads ?? "—"} · Lượt gọi mô hình · {receipt.modelCalls ?? "—"}{receipt.replanningRounds !== null ? ` · Vòng lập lại kế hoạch · ${receipt.replanningRounds}` : ""}</p>
      <details>
        <summary>Chi tiết số lượt sử dụng</summary>
        <dl className="mt-2 grid grid-cols-[minmax(0,1fr)_auto] gap-x-4 gap-y-1">
          <dt>Lượt đọc được cấp phép</dt><dd>{receipt.admissions ?? "—"}</dd>
          <dt>Lượt đọc tính vào ngân sách</dt><dd>{receipt.charged ?? "—"}</dd>
          <dt>Lượt đọc đã hoàn vào ngân sách</dt><dd>{receipt.refunded ?? "—"}</dd>
          <dt>Yêu cầu đếm token</dt><dd>{receipt.counted ?? "—"}</dd>
          <dt>Yêu cầu sinh phản hồi</dt><dd>{receipt.generated ?? "—"}</dd>
          <dt>Token theo bản ghi</dt><dd>{receipt.tokens ?? "—"}</dd>
        </dl>
      </details>
      {receipt.hypotheses.length > 0 && (
        <div className="space-y-1">
          <p><strong>Giả thuyết suy luận ({receipt.hypotheses.length})</strong></p>
          <ul className="space-y-1 pl-4 list-disc" aria-label="Danh sách giả thuyết suy luận">
            {receipt.hypotheses.map((h) => (
              <li key={`${h.code}-${h.description}`}>
                <strong>[{h.statusLabel}]</strong> {h.description}
                {h.supportingRefs.length > 0 && ` · Ủng hộ: ${h.supportingRefs.join(", ")}`}
                {h.contradictingRefs.length > 0 && ` · Bác bỏ: ${h.contradictingRefs.join(", ")}`}
                {h.missingFacts.length > 0 && ` · Thiếu: ${h.missingFacts.join(", ")}`}
              </li>
            ))}
          </ul>
        </div>
      )}
      {receipt.plan.length > 0 && <>
        <p><strong>Kế hoạch tại thời điểm ghi nhận</strong> · Xem kết quả thực thi và kiểm chứng ở bản ghi riêng.</p>
        <ol className="list-decimal space-y-1 pl-5">
          {receipt.plan.map(({ key, label, description }) => <li key={key}>{label} · {description}</li>)}
        </ol>
      </>}
    </section>
  );
}
