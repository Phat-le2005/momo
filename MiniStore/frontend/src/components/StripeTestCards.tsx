"use client";

import { useId, useState } from "react";

const cards = [
  { number: "4242 4242 4242 4242", label: "Thanh toán thành công", description: "Dành cho lần thử đầu tiên." },
  { number: "4000 0000 0000 3220", label: "Xác thực 3D Secure", description: "Hoàn tất bước xác thực mẫu trên Stripe." },
  { number: "4000 0000 0000 9995", label: "Không đủ số dư", description: "Stripe từ chối vì không đủ số dư." },
  { number: "4000 0000 0000 0127", label: "Sai mã CVC", description: "Stripe báo lỗi CVC khi nhập 123." },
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
    <fieldset className="min-w-0 rounded-xl border border-slate-200 bg-slate-50 px-3 pb-3 sm:px-4">
      <legend className="px-1 text-sm font-bold text-slate-900">Chọn thẻ thử Stripe</legend>
      <p className="mb-3 mt-1 text-xs leading-relaxed text-slate-600">
        Giao dịch kiểm thử. Không sử dụng tiền thật. Sao chép số thẻ để dán vào biểu mẫu của Stripe.
      </p>
      <div className="grid gap-2 sm:grid-cols-2">
        {cards.map((card) => (
          <div key={card.number} className={`min-w-0 rounded-lg border bg-white p-2.5 ${
            selected === card.number ? "border-[var(--fs-action)]" : "border-slate-200"
          }`}>
            <label className="flex cursor-pointer items-start gap-2">
              <input type="radio" name={groupName} checked={selected === card.number}
                className="mt-0.5 accent-[var(--fs-action)]" aria-label={card.label}
                onChange={() => {
                  setSelected(card.number);
                  setCopyStatus("");
                }} />
              <span>
                <strong className="block text-xs text-slate-900">{card.label}</strong>
                <span className="block text-xs text-slate-600">{card.description}</span>
              </span>
            </label>
            <div className="mt-1.5 flex flex-wrap items-center justify-between gap-x-2">
              <code className="select-all whitespace-nowrap text-xs font-semibold text-slate-900">{card.number}</code>
              <button type="button" aria-label={`Sao chép số thẻ ${card.label.toLowerCase()}`}
                onClick={() => void copyCard(card)}
                className="min-h-10 rounded-md px-1 text-xs font-bold text-blue-700 hover:underline">
                Sao chép
              </button>
            </div>
          </div>
        ))}
      </div>
      <p className="mt-3 text-xs leading-relaxed text-slate-700">
        Hết hạn <strong>12/34</strong> · CVC <strong>123</strong> · Tên <strong>NGUYEN VAN A</strong> · ZIP <strong>10001</strong> nếu được hỏi.
      </p>
      <p role="status" className="text-xs font-semibold text-slate-800">{copyStatus}</p>
    </fieldset>
  );
}
