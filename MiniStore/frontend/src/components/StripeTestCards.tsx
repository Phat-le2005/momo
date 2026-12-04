"use client";

import { useId, useState } from "react";

const cards = [
  { number: "4242 4242 4242 4242", label: "Thanh toán thành công", description: "Dùng để thử đặt hàng thành công." },
  { number: "4000 0000 0000 3220", label: "Xác thực 3D Secure", description: "Stripe yêu cầu xác thực thẻ." },
  { number: "4000 0000 0000 9995", label: "Không đủ số dư", description: "Stripe từ chối giao dịch." },
  { number: "4000 0000 0000 0127", label: "Sai mã CVC", description: "Stripe báo lỗi khi nhập CVC 123." },
];

const cardDetails = [
  { label: "Hết hạn", value: "12/34" },
  { label: "CVC", value: "123" },
  { label: "Tên chủ thẻ", value: "NGUYEN VAN A" },
  { label: "ZIP (nếu cần)", value: "10001" },
];

export function StripeTestCards() {
  const groupName = useId();
  const [selected, setSelected] = useState(cards[0].number);
  const [copyStatus, setCopyStatus] = useState("");

  async function copyCard(card: (typeof cards)[number]) {
    setSelected(card.number);
    try {
      await navigator.clipboard.writeText(card.number.replaceAll(" ", ""));
      setCopyStatus(`Đã sao chép số thẻ ${card.label.toLowerCase()}.`);
    } catch {
      setCopyStatus(`Không sao chép tự động được. Hãy nhập số thẻ ${card.number} trên Stripe.`);
    }
  }

  return (
    <fieldset className="min-w-0">
      <legend className="text-lg font-bold text-[var(--fs-ink)] sm:text-xl">Chọn thẻ thử Stripe</legend>
      <p className="mt-1 text-sm leading-relaxed text-[var(--fs-muted)]">
        Sao chép số thẻ để nhập trên Stripe. Giao dịch thử không trừ tiền thật.
      </p>
      <div className="mt-4 grid gap-3 sm:grid-cols-2">
        {cards.map((card) => (
          <div key={card.number} className={`@container min-w-0 rounded-xl border p-3.5 sm:p-4 ${
            selected === card.number ? "border-[var(--fs-action)] bg-[#fff7f9]" : "border-[var(--fs-line)] bg-white"
          }`}>
            <label className="flex cursor-pointer items-start gap-2">
              <input type="radio" name={groupName} checked={selected === card.number}
                className="mt-1 size-4 shrink-0 accent-[var(--fs-action)]" aria-label={card.label}
                aria-describedby={`${groupName}-${card.number.slice(-4)}`}
                onChange={() => {
                  setSelected(card.number);
                  setCopyStatus("");
                }} />
              <span>
                <strong className="block text-sm text-[var(--fs-ink)] sm:text-base">{card.label}</strong>
                <span id={`${groupName}-${card.number.slice(-4)}`} className="block text-xs text-[var(--fs-muted)] sm:text-sm">
                  {card.description}
                </span>
              </span>
            </label>
            <p className="my-3 select-all whitespace-nowrap text-[clamp(1.125rem,8.2cqi,1.5rem)] leading-tight font-bold tracking-tight tabular-nums text-[var(--fs-ink)]">
              {card.number}
            </p>
            <button type="button" aria-label={`Sao chép số thẻ ${card.label.toLowerCase()}`}
              onClick={() => void copyCard(card)}
              className="min-h-10 rounded-lg border border-[var(--fs-line)] bg-white px-3 text-sm font-semibold text-[var(--fs-ink)] hover:border-[var(--fs-action)] hover:text-[var(--fs-action)]">
              Sao chép số thẻ
            </button>
          </div>
        ))}
      </div>
      <p role="status" className="text-sm font-semibold text-[var(--fs-ink)] not-empty:mt-3">{copyStatus}</p>
      <dl className="mt-4 grid grid-cols-2 gap-x-3 gap-y-2 rounded-lg bg-slate-50 px-3 py-3 sm:grid-cols-4 sm:px-4">
        {cardDetails.map(({ label, value }) => (
          <div key={label}>
            <dt className="text-xs text-[var(--fs-muted)]">{label}</dt>
            <dd className="mt-0.5 text-sm font-semibold text-[var(--fs-ink)]">{value}</dd>
          </div>
        ))}
      </dl>
    </fieldset>
  );
}
