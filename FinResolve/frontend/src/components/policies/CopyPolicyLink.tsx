"use client";

import { useState } from "react";

export function CopyPolicyLink() {
  const [status, setStatus] = useState("");
  return (
    <div className="flex flex-wrap items-center gap-3 text-sm">
      <button className="rounded-lg border border-blue-200 bg-white px-3 py-2 font-semibold text-blue-800"
        onClick={async () => {
          try {
            await navigator.clipboard.writeText(window.location.href);
            setStatus("Đã sao chép liên kết.");
          } catch {
            setStatus("Bạn có thể sao chép liên kết từ thanh địa chỉ.");
          }
        }}>Sao chép liên kết</button>
      <span role="status">{status}</span>
    </div>
  );
}
