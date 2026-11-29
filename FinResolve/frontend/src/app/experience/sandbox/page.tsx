"use client";

import Link from "next/link";
import { useExperienceSession } from "@/providers/ExperienceSessionProvider";

export default function ExperienceSandboxPage() {
  const { storefrontUrl, envName, overview, workspaceRole, scanNow, scanning } =
    useExperienceSession();

  return (
    <div className="space-y-6">
      <section className="rounded-3xl border border-[#DBEAFE] bg-white p-6 shadow-xs">
        <h2 className="text-base font-bold text-[#0B1739]">
          Phòng thử nghiệm dành cho Ban Giám Khảo ({envName})
        </h2>
        <p className="mt-1 text-xs leading-relaxed text-[#475569]">
          Khu vực tách biệt khỏi không gian quản lý doanh nghiệp thông thường. Bạn có thể mở cửa
          hàng FinShop LIVE để tạo giao dịch thực, tải ảnh biên lai hoặc kích hoạt các tình huống
          được phép trong sandbox và quan sát AI Guardian tự phát hiện từ dữ liệu quan sát.
        </p>

        <div className="mt-4 flex flex-wrap gap-2.5">
          <a
            href={storefrontUrl}
            target="_blank"
            rel="noreferrer"
            className="rounded-xl bg-[#2563EB] px-4 py-2 text-xs font-semibold text-white hover:bg-[#1D4ED8]"
          >
            Mở cửa hàng FinShop LIVE ↗
          </a>
          <button
            type="button"
            disabled={scanning}
            onClick={() => void scanNow()}
            className="rounded-xl border border-[#CBD5E1] bg-white px-4 py-2 text-xs font-semibold text-[#0B1739] hover:bg-[#F8FAFC] disabled:opacity-50"
          >
            {scanning ? "Đang quét..." : "Quét đồng bộ ngay"}
          </button>
          <Link
            href="/experience/incidents"
            className="rounded-xl border border-[#BFDBFE] bg-[#EAF3FF] px-4 py-2 text-xs font-semibold text-[#1D4ED8]"
          >
            Xem sự cố phát hiện →
          </Link>
        </div>
      </section>

      <section className="rounded-3xl border border-[#E2E8F0] bg-white p-6 text-xs shadow-xs">
        <h3 className="text-sm font-bold text-[#0B1739]">Nguyên tắc bảo mật Sandbox</h3>
        <ul className="mt-3 list-disc space-y-1.5 pl-5 text-[#475569]">
          <li>
            Quyền phiên hiện tại: <strong className="text-[#0B1739]">{workspaceRole}</strong> ·
            World Epoch: <strong className="text-[#0B1739]">{overview?.world_epoch ?? 1}</strong>.
          </li>
          <li>
            Không gửi ground truth hoặc tên lỗi trước cho AI Agent; Agent tự phát hiện từ dữ liệu
            quan sát thực.
          </li>
          <li>
            Không bao giờ lộ API Key, Service Key, Write Key hoặc Chaos Admin Key trên trình duyệt.
          </li>
          <li>
            Lưu ý phạm vi: Freeform Chaos nâng cao sẽ được hoàn thiện ở giai đoạn tiếp theo (Prompt
            16); chỉ các thao tác đã kiểm thử trong FinShop LIVE được kích hoạt tại đây.
          </li>
        </ul>
      </section>
    </div>
  );
}
