import Link from "next/link";

const SIX_AGENTS = [
  {
    step: "01",
    name: "Supervisor",
    role: "Điều phối & Hàng đợi",
    desc: "Tiếp nhận bất thường bất đồng bộ (HTTP 202), phân luồng và giữ chốt an toàn.",
    dot: "bg-emerald-500",
    accent: "from-emerald-500 to-teal-500",
  },
  {
    step: "02",
    name: "AI Planner",
    role: "Gemini LLM Reasoning",
    desc: "Lập kế hoạch điều tra đa bước, đối chiếu chéo giả thuyết từ bằng chứng thật.",
    dot: "bg-violet-500",
    accent: "from-violet-600 to-indigo-500",
  },
  {
    step: "03",
    name: "Tool Gateway",
    role: "Công cụ đọc Read-Only",
    desc: "Truy vấn sổ cái, đơn hàng, lịch sử hoàn tiền & tồn kho có kiểm soát phạm vi.",
    dot: "bg-blue-500",
    accent: "from-blue-600 to-sky-500",
  },
  {
    step: "04",
    name: "Policy Engine",
    role: "Kiểm soát & Chống gian lận",
    desc: "Chặn hoàn tiền trùng, biên lai giả, Prompt Injection và áp dụng chốt phê duyệt.",
    dot: "bg-amber-500",
    accent: "from-amber-500 to-orange-500",
  },
  {
    step: "05",
    name: "Action Executor",
    role: "Thực thi Idempotent",
    desc: "Chỉ chạy sau khi có phê duyệt hợp lệ, đảm bảo tuyệt đối không thực thi trùng lặp.",
    dot: "bg-rose-500",
    accent: "from-rose-500 to-pink-500",
  },
  {
    step: "06",
    name: "Verifier",
    role: "Kiểm chứng hậu điều kiện",
    desc: "Đọc ngược trạng thái sau commit — hồ sơ chỉ RESOLVED khi kiểm chứng PASSED.",
    dot: "bg-teal-500",
    accent: "from-teal-500 to-emerald-500",
  },
] as const;

const PILLARS = [
  {
    badge: "Zero-Trust Read-Only",
    badgeCls: "bg-blue-50 text-blue-800 border-blue-200",
    title: "Giám sát độc lập FinShop LIVE",
    desc: "Quét sự kiện đơn hàng & thanh toán từ phiên Livestream qua HTTP Read-Only mỗi 5 giây — tuyệt đối không truy cập trực tiếp DB cửa hàng.",
  },
  {
    badge: "Evidence-First AI",
    badgeCls: "bg-violet-50 text-violet-800 border-violet-200",
    title: "Không tin lời khai chưa xác thực",
    desc: "Mọi biên lai ảnh/văn bản đều được gắn nhãn UNTRUSTED_CLAIM và bắt buộc đối chiếu chéo với sổ cái thanh toán thật trước khi kết luận.",
  },
  {
    badge: "Human-in-the-Loop",
    badgeCls: "bg-amber-50 text-amber-800 border-amber-200",
    title: "Chốt phê duyệt hành động tài chính",
    desc: "Các thao tác nhạy cảm như hoàn tiền hay đồng bộ đơn hàng đều dừng tại Hộp thư phê duyệt, minh bạch toàn bộ bằng chứng dẫn chiếu.",
  },
  {
    badge: "Closed-Loop Verification",
    badgeCls: "bg-emerald-50 text-emerald-800 border-emerald-200",
    title: "Kiểm chứng độc lập sau thực thi",
    desc: "Verifier tự động đọc lại dữ liệu sau commit để xác nhận phục hồi thực sự — không bao giờ báo thành công giả.",
  },
] as const;

const PORTALS = [
  {
    href: "/experience",
    tag: "Admin · Vận hành",
    tagCls: "bg-indigo-50 text-indigo-800 border-indigo-200",
    accent: "from-indigo-600 to-blue-600",
    title: "Không gian vận hành (Admin)",
    desc: "Tổng quan vận hành, việc cần xử lý, quản lý sự cố, bản đồ giám sát FinShop LIVE, giao dịch & báo cáo.",
    cta: "Mở trang Admin →",
  },
  {
    href: "/demo?tab=mission-control",
    tag: "Live Demo · Ban Giám Khảo",
    tagCls: "bg-blue-50 text-blue-800 border-blue-200",
    accent: "from-blue-600 to-sky-500",
    title: "AI Mission Control",
    desc: "Kích hoạt 20 kịch bản tình huống & 4 kịch bản bơm lỗi trực tiếp vào FinShop LIVE bằng 1 cú bấm.",
    cta: "Mở Mission Control →",
  },
  {
    href: "/demo?tab=agent-console&source=mission-control",
    tag: "Observability · 6 Agent",
    tagCls: "bg-emerald-50 text-emerald-800 border-emerald-200",
    accent: "from-emerald-500 to-teal-500",
    title: "Agent Console",
    desc: "Theo dõi trực tiếp bản đồ tương tác 6 Agent, dòng nhật ký thực thi, công cụ đã gọi, bằng chứng và Replay.",
    cta: "Mở Agent Console →",
  },
  {
    href: "/policies",
    tag: "Policy Registry",
    tagCls: "bg-amber-50 text-amber-800 border-amber-200",
    accent: "from-amber-500 to-orange-500",
    title: "Kho chính sách & Quy tắc",
    desc: "Xem bộ quy tắc kiểm soát rủi ro, hạn mức hoàn tiền và cơ chế phòng thủ Prompt Injection đang áp dụng.",
    cta: "Xem Kho chính sách →",
  },
] as const;

export default function HomePage() {
  return (
    <div className="space-y-8 pb-6">
      {/* Hero Section */}
      <section className="mc-hero-surface rounded-3xl border border-blue-200/80 p-7 shadow-sm sm:p-10">
        <div className="mc-shimmer-bar" aria-hidden="true" />
        <div className="max-w-4xl space-y-4">
          <div className="flex flex-wrap items-center gap-2">
            <span className="inline-flex items-center gap-2 rounded-full border border-blue-200 bg-blue-50/90 px-3.5 py-1 text-xs font-bold tracking-wide text-blue-800">
              <span className="mc-pulse-dot h-2 w-2 rounded-full bg-emerald-500 text-emerald-500" />
              FINRESOLVE AI · MULTI-AGENT FINTECH GUARDIAN
            </span>
            <span className="rounded-full border border-emerald-200 bg-emerald-50/80 px-3 py-1 text-xs font-semibold text-emerald-800">
              Live Gemini LLM · Closed-Loop Verification
            </span>
          </div>

          <h1 className="text-3xl font-extrabold tracking-tight text-slate-900 sm:text-4xl sm:leading-[1.18]">
            Tự động phát hiện, điều tra &amp; khôi phục sự cố thanh toán thời gian thực
          </h1>

          <p className="max-w-3xl text-base leading-relaxed text-slate-600">
            <strong>FinResolve AI</strong> là hệ thống điều phối đa tác tử (6 Agent chuyên biệt) bảo
            vệ vận hành tài chính cho thương mại điện tử &amp; bán hàng Livestream. Mọi quyết định đều
            dựa trên bằng chứng sổ cái thật, đi qua Policy Engine, chốt phê duyệt con người và
            Verifier kiểm chứng độc lập sau commit.
          </p>

          <div className="flex flex-wrap items-center gap-3 pt-2">
            <Link
              href="/demo?tab=mission-control"
              className="mc-cta-shine inline-flex items-center gap-2 rounded-xl px-5 py-3 text-sm font-bold text-white shadow-sm"
            >
              ⚡ Trải nghiệm AI Mission Control
            </Link>
            <Link
              href="/experience"
              className="mc-card-lift inline-flex items-center gap-2 rounded-xl border border-slate-300 bg-white px-5 py-3 text-sm font-bold text-slate-900 hover:border-blue-400 hover:text-blue-800"
            >
              Vào trang Admin (/experience) →
            </Link>
            <a
              href="http://localhost:3100/live"
              target="_blank"
              rel="noreferrer"
              className="mc-card-lift inline-flex items-center gap-2 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm font-bold text-rose-700 hover:bg-rose-100"
            >
              <span className="mc-pulse-dot h-2 w-2 rounded-full bg-rose-500 text-rose-500" />
              Phòng FinShop LIVE ↗
            </a>
          </div>
        </div>

        {/* Highlight Metrics Strip */}
        <div className="mt-8 grid gap-3 border-t border-slate-200/80 pt-6 sm:grid-cols-2 lg:grid-cols-4">
          {[
            { value: "6 Agents", label: "Vòng lặp điều tra & kiểm chứng khép kín" },
            { value: "Read-Only", label: "Giám sát FinShop LIVE không chạm DB shop" },
            { value: "20+ Kịch bản", label: "Chống biên lai giả, hoàn trùng & Prompt Injection" },
            { value: "100% Audit", label: "Truy vết đầy đủ từng bước trên Agent Console" },
          ].map((stat) => (
            <div
              key={stat.value}
              className="rounded-xl border border-slate-200/80 bg-white/85 px-4 py-3 backdrop-blur-xs"
            >
              <div className="text-lg font-extrabold tracking-tight text-blue-800">{stat.value}</div>
              <div className="mt-0.5 text-xs text-slate-600">{stat.label}</div>
            </div>
          ))}
        </div>
      </section>

      {/* 6-Agent Architecture Section */}
      <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-xs">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <span className="text-xs font-bold uppercase tracking-wider text-blue-700">
              Kiến trúc điều phối khép kín
            </span>
            <h2 className="mt-1 text-xl font-extrabold tracking-tight text-slate-900">
              6 Agent phối hợp theo nguyên tắc Bằng chứng trước — Kiểm chứng sau
            </h2>
          </div>
          <Link
            href="/demo?tab=agent-console&source=mission-control"
            className="text-xs font-bold text-blue-700 hover:underline"
          >
            Xem bản đồ 6 Agent chạy trực tiếp →
          </Link>
        </div>

        <div className="mt-5 grid gap-3.5 sm:grid-cols-2 lg:grid-cols-3">
          {SIX_AGENTS.map((agent) => (
            <div
              key={agent.step}
              className="mc-card-lift relative overflow-hidden rounded-xl border border-slate-200 bg-slate-50/50 p-4"
            >
              <span className={`absolute inset-x-0 top-0 h-1 bg-gradient-to-r ${agent.accent}`} />
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <span className={`h-2.5 w-2.5 rounded-full ${agent.dot}`} />
                  <span className="text-sm font-extrabold text-slate-900">{agent.name}</span>
                </div>
                <span className="font-mono text-xs font-bold text-slate-400">{agent.step}</span>
              </div>
              <div className="mt-1 text-xs font-semibold text-blue-700">{agent.role}</div>
              <p className="mt-1.5 text-xs leading-relaxed text-slate-600">{agent.desc}</p>
            </div>
          ))}
        </div>
      </section>

      {/* 4 Core Pillars */}
      <section className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        {PILLARS.map((pillar) => (
          <div
            key={pillar.title}
            className="mc-card-lift rounded-2xl border border-slate-200 bg-white p-5 shadow-2xs"
          >
            <span
              className={`inline-block rounded-full border px-2.5 py-0.5 text-[11px] font-bold ${pillar.badgeCls}`}
            >
              {pillar.badge}
            </span>
            <h3 className="mt-3 text-sm font-extrabold text-slate-900">{pillar.title}</h3>
            <p className="mt-1.5 text-xs leading-relaxed text-slate-600">{pillar.desc}</p>
          </div>
        ))}
      </section>

      {/* Quick Portal Directory */}
      <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-xs">
        <div className="mb-4">
          <span className="text-xs font-bold uppercase tracking-wider text-blue-700">
            Cổng truy cập nhanh
          </span>
          <h2 className="mt-1 text-xl font-extrabold tracking-tight text-slate-900">
            Chọn không gian làm việc
          </h2>
        </div>

        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          {PORTALS.map((portal) => (
            <Link
              key={portal.href}
              href={portal.href}
              className="mc-card-lift group relative flex flex-col justify-between overflow-hidden rounded-xl border border-slate-200 bg-slate-50/40 p-4 hover:border-blue-400 hover:bg-white"
            >
              <span className={`absolute inset-x-0 top-0 h-1 bg-gradient-to-r ${portal.accent}`} />
              <div>
                <span
                  className={`inline-block rounded-full border px-2 py-0.5 text-[10px] font-bold ${portal.tagCls}`}
                >
                  {portal.tag}
                </span>
                <h3 className="mt-2.5 text-sm font-extrabold text-slate-900 group-hover:text-blue-800">
                  {portal.title}
                </h3>
                <p className="mt-1.5 text-xs leading-relaxed text-slate-600">{portal.desc}</p>
              </div>
              <div className="mt-4 text-xs font-bold text-blue-700 group-hover:translate-x-0.5 transition-transform">
                {portal.cta}
              </div>
            </Link>
          ))}
        </div>
      </section>
    </div>
  );
}
