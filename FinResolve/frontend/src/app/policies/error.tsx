"use client";

export default function PolicyError({ reset }: { reset: () => void }) {
  return (
    <section role="alert" className="rounded-xl border border-blue-100 bg-white p-6">
      <h1 className="text-xl font-bold">Kho chính sách tạm thời chưa tải được</h1>
      <button onClick={reset} className="mt-4 rounded-lg bg-blue-800 px-4 py-2 text-white">Thử lại</button>
    </section>
  );
}
