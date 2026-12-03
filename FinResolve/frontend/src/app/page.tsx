import Link from "next/link";

const METRICS = [
  {
    value: "6 Agents",
    label: "Vòng lặp điều tra & kiểm chứng khép kín",
    sub: "Supervisor · Planner · Tools · Policy · Executor · Verifier",
  },
  {
    value: "< 5 giây",
    label: "Phát hiện bất thường trên FinShop LIVE",
    sub: "Quét HTTP Read-Only tự động, không chạm DB cửa hàng",
  },
  {
    value: "100%",
    label: "Mọi quyết định gắn với bằng chứng sổ cái",
    sub: "Chặn biên lai giả, hoàn tiền trùng & Prompt Injection",
  },
  {
    value: "0 lỗi lặp",
    label: "Thực thi tài chính chuẩn Idempotent",
    sub: "Dừng tại chốt phê duyệt & đọc ngược Verifier sau commit",
  },
] as const;

const MODULES = [
  {
    tag: "01 · Thu thập dữ liệu",
    title: "Kết nối đa nguồn Zero-Trust",
    desc: "Quan sát liên tục đơn hàng Livestream, thanh toán và tồn kho qua API Read-Only tách biệt hoàn toàn với cơ sở dữ liệu kinh doanh.",
    icon: (
      <>
        <ellipse cx="12" cy="5" rx="8" ry="3" />
        <path d="M4 5v6c0 1.7 3.6 3 8 3s8-1.3 8-3V5" />
        <path d="M4 11v6c0 1.7 3.6 3 8 3s8-1.3 8-3v-6" />
      </>
    ),
  },
  {
    tag: "02 · Đối soát AI",
    title: "Lập kế hoạch bằng Gemini LLM",
    desc: "Tự động phân tích khiếu nại, đối chiếu chéo sổ cái thanh toán, phát hiện lệch số tiền hoặc đơn hàng chưa đồng bộ chỉ trong vài giây.",
    icon: <path d="m12 3 2.3 6.7L21 12l-6.7 2.3L12 21l-2.3-6.7L3 12l6.7-2.3Z" />,
  },
  {
    tag: "03 · Chống gian lận",
    title: "Phòng thủ biên lai giả & Injection",
    desc: "Mọi lời khai của khách hàng là UNTRUSTED_CLAIM. Hệ thống từ chối mọi chỉ thị ép xác nhận thanh toán nếu sổ cái không có giao dịch thật.",
    icon: (
      <>
        <path d="m12 3 8 3v6c0 5-8 9-8 9s-8-4-8-9V6Z" />
        <path d="m9 12 2 2 4-4" />
      </>
    ),
  },
  {
    tag: "04 · Kiểm soát chính sách",
    title: "Policy Engine & Phê duyệt con người",
    desc: "Kiểm tra hạn mức hoàn tiền, lịch sử giao dịch và dừng tại Hộp thư phê duyệt để nhân sự vận hành ra quyết định minh bạch.",
    icon: (
      <>
        <rect x="4" y="4" width="16" height="16" rx="3" />
        <path d="M8 9h8M8 13h5M8 17h3" />
      </>
    ),
  },
  {
    tag: "05 · Thực thi an toàn",
    title: "Action Executor chuẩn Idempotent",
    desc: "Chỉ thực thi sau khi có phê duyệt hợp lệ kèm khóa chống trùng lặp — loại bỏ rủi ro hoàn tiền 2 lần hoặc cập nhật sai đơn hàng.",
    icon: <path d="M2 12h4l3-7 4 14 3-7h6" />,
  },
  {
    tag: "06 · Kiểm chứng độc lập",
    title: "Verifier đọc ngược sau Commit",
    desc: "Tự động đọc lại trạng thái cuối cùng từ nguồn xác thực sau khi thực thi. Hồ sơ chỉ đóng RESOLVED khi kiểm chứng đạt PASSED.",
    icon: (
      <>
        <circle cx="12" cy="12" r="9" />
        <path d="m8.5 12.2 2.3 2.3 4.7-4.8" />
      </>
    ),
  },
] as const;

const RECON_ROWS = [
  {
    order: "ORD-LIVE-8821",
    source: "FinShop LIVE · MoMo",
    issue: "Đã thu 450.000 ₫ nhưng đơn kẹt chờ thanh toán",
    verdict: "Đã đồng bộ & Verifier PASSED",
    verdictCls: "bg-emerald-50 text-emerald-800 border-emerald-200",
    dot: "bg-emerald-500",
  },
  {
    order: "ORD-RCPT-9014",
    source: "Biên lai khiếu nại",
    issue: "Khai báo 1.500.000 ₫ — Sổ cái thật chỉ 150.000 ₫",
    verdict: "Chặn xác nhận · Chờ bằng chứng",
    verdictCls: "bg-rose-50 text-rose-800 border-rose-200",
    dot: "bg-rose-500",
  },
  {
    order: "ORD-REF-4120",
    source: "Yêu cầu hoàn tiền",
    issue: "Hoàn 120.000 ₫ / 320.000 ₫ khả dụng trên sổ cái",
    verdict: "Hợp lệ · Chờ phê duyệt → Thực thi",
    verdictCls: "bg-amber-50 text-amber-800 border-amber-200",
    dot: "bg-amber-500",
  },
] as const;

const PORTALS = [
  {
    href: "/experience",
    label: "Không gian vận hành (Admin)",
    sub: "Quản trị tổng quan, sự cố, giám sát & báo cáo",
    badge: "Admin",
  },
  {
    href: "/demo?tab=mission-control",
    label: "AI Mission Control",
    sub: "20 kịch bản tình huống & 4 test bơm lỗi FinShop LIVE",
    badge: "Live Demo",
  },
  {
    href: "/demo?tab=agent-console&source=mission-control",
    label: "Agent Console (6 Agent)",
    sub: "Bản đồ tương tác 6 Agent, nhật ký, bằng chứng & Replay",
    badge: "Trace",
  },
  {
    href: "/policies",
    label: "Kho chính sách & Quy tắc",
    sub: "Bộ quy tắc rủi ro, hạn mức hoàn tiền & bảo mật AI",
    badge: "Policy",
  },
] as const;

export default function HomePage() {
  return (
    <div className="space-y-12 pb-12">
      {/* 1. Optimus-Inspired Centered Enterprise Hero */}
      <section className="mc-hero-surface rounded-3xl border border-slate-200/90 px-6 pb-8 pt-10 shadow-xs sm:px-10 sm:pt-14">
        <div className="mc-shimmer-bar" aria-hidden="true" />

        <div className="mx-auto max-w-3xl text-center">
          <div className="inline-flex items-center gap-2 rounded-full border border-blue-200 bg-white/90 px-4 py-1.5 text-xs font-bold tracking-wide text-blue-800 shadow-2xs">
            <span className="mc-pulse-dot h-2 w-2 rounded-full bg-emerald-500 text-emerald-500" />
            FINRESOLVE AI · HẠ TẦNG ĐỐI SOÁT &amp; KHÔI PHỤC THANH TOÁN TỰ HÀNH
          </div>

          <h1 className="mt-6 text-3xl font-extrabold tracking-tight text-slate-950 sm:text-5xl sm:leading-[1.12]">
            Đối soát &amp; Khôi phục Thanh toán{" "}
            <span className="bg-gradient-to-r from-blue-700 via-indigo-600 to-blue-600 bg-clip-text text-transparent">
              Tự động bằng Multi-Agent AI
            </span>
          </h1>

          <p className="mx-auto mt-5 max-w-2xl text-base leading-relaxed text-slate-600 sm:text-[17px]">
            Nền tảng AI giám sát cửa hàng Livestream theo thời gian thực, đối chiếu sổ cái đa nguồn
            bằng Gemini LLM, giữ chốt phê duyệt con người và kiểm chứng độc lập sau mọi hành động
            tài chính.
          </p>

          <div className="mt-7 flex flex-wrap items-center justify-center gap-3">
            <Link
              href="/demo?tab=mission-control"
              className="mc-cta-shine inline-flex items-center gap-2 rounded-xl px-6 py-3.5 text-sm font-bold text-white shadow-md"
            >
              ⚡ Trải nghiệm Live Demo
            </Link>
            <Link
              href="/experience"
              className="mc-card-lift inline-flex items-center gap-2 rounded-xl border border-slate-300 bg-white px-6 py-3.5 text-sm font-bold text-slate-900 hover:border-blue-500 hover:text-blue-800"
            >
              Vào Không gian Admin →
            </Link>
            <a
              href="http://localhost:3100/live"
              target="_blank"
              rel="noreferrer"
              className="mc-card-lift inline-flex items-center gap-2 rounded-xl border border-rose-200 bg-rose-50 px-5 py-3.5 text-sm font-bold text-rose-700 hover:bg-rose-100"
            >
              <span className="mc-pulse-dot h-2 w-2 rounded-full bg-rose-500 text-rose-500" />
              Phòng FinShop LIVE ↗
            </a>
          </div>
        </div>

        {/* Full-Width Clean Product Preview Frame (Signature Enterprise Fintech Showcase) */}
        <div className="mx-auto mt-10 max-w-5xl overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-xl shadow-slate-900/5">
          {/* Mockup Window Bar */}
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 bg-slate-50/90 px-4 py-2.5">
            <div className="flex items-center gap-2">
              <span className="h-2.5 w-2.5 rounded-full bg-slate-300" />
              <span className="h-2.5 w-2.5 rounded-full bg-slate-300" />
              <span className="h-2.5 w-2.5 rounded-full bg-slate-300" />
              <span className="ml-2 text-xs font-bold text-slate-700">
                FinResolve Reconciliation &amp; Guardian Matrix
              </span>
            </div>
            <div className="flex items-center gap-2 text-[11px] font-semibold">
              <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-200 bg-emerald-50 px-2.5 py-0.5 text-emerald-800">
                <span className="h-1.5 w-1.5 rounded-full bg-emerald-500" />
                Zero-Trust Read-Only
              </span>
              <span className="rounded-full border border-blue-200 bg-blue-50 px-2.5 py-0.5 text-blue-800">
                Gemini 3.5 Flash Lite
              </span>
            </div>
          </div>

          <div className="grid gap-0 lg:grid-cols-12">
            {/* Left Sources Column */}
            <div className="border-b border-slate-200 bg-slate-50/50 p-5 lg:col-span-4 lg:border-b-0 lg:border-r">
              <div className="text-[11px] font-bold uppercase tracking-wider text-slate-500">
                Nguồn dữ liệu đối chiếu
              </div>
              <div className="mt-3 space-y-2.5">
                {[
                  { name: "FinShop LIVE (:3100)", desc: "Đơn hàng & Sự kiện Livestream", dot: "bg-rose-500" },
                  { name: "Sổ cái Thanh toán", desc: "Giao dịch ví MoMo / VNPAY", dot: "bg-blue-600" },
                  { name: "Lịch sử Hoàn tiền", desc: "Số dư khả dụng & Chống lặp", dot: "bg-amber-500" },
                  { name: "Kho chính sách (Policy)", desc: "Hạn mức & Luật chống giả mạo", dot: "bg-emerald-500" },
                ].map((src) => (
                  <div
                    key={src.name}
                    className="flex items-center justify-between rounded-xl border border-slate-200/90 bg-white px-3.5 py-2.5 text-xs shadow-2xs"
                  >
                    <div className="flex items-center gap-2.5">
                      <span className={`h-2.5 w-2.5 rounded-full ${src.dot}`} />
                      <div>
                        <div className="font-bold text-slate-900">{src.name}</div>
                        <div className="text-[11px] text-slate-500">{src.desc}</div>
                      </div>
                    </div>
                    <span className="text-[10px] font-bold text-emerald-700">LIVE</span>
                  </div>
                ))}
              </div>
            </div>

            {/* Right Live Reconciliation Queue */}
            <div className="p-5 lg:col-span-8">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="text-[11px] font-bold uppercase tracking-wider text-slate-500">
                  Hàng đợi xử lý bất thường &amp; Kiểm chứng tự động
                </div>
                <Link
                  href="/demo?tab=mission-control"
                  className="text-xs font-bold text-blue-700 hover:underline"
                >
                  Chạy thử trực tiếp →
                </Link>
              </div>

              <div className="mt-3 space-y-2.5">
                {RECON_ROWS.map((row) => (
                  <div
                    key={row.order}
                    className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200/90 bg-slate-50/40 px-4 py-3 text-xs transition hover:border-blue-200 hover:bg-white"
                  >
                    <div className="space-y-0.5">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className={`h-2 w-2 rounded-full ${row.dot}`} />
                        <span className="font-mono font-bold text-slate-900">{row.order}</span>
                        <span className="text-[11px] text-slate-500">· {row.source}</span>
                      </div>
                      <div className="text-slate-700">{row.issue}</div>
                    </div>
                    <span
                      className={`shrink-0 rounded-full border px-2.5 py-1 text-[11px] font-bold ${row.verdictCls}`}
                    >
                      {row.verdict}
                    </span>
                  </div>
                ))}
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* 2. Institutional Metrics Strip */}
      <section className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        {METRICS.map((m) => (
          <div
            key={m.value}
            className="mc-card-lift rounded-2xl border border-slate-200 bg-white p-6 shadow-2xs"
          >
            <div className="text-3xl font-extrabold tracking-tight text-blue-700">{m.value}</div>
            <div className="mt-2 text-sm font-bold text-slate-900">{m.label}</div>
            <p className="mt-1 text-xs leading-relaxed text-slate-500">{m.sub}</p>
          </div>
        ))}
      </section>

      {/* 3. Modular 6-Capability Platform Grid (Optimus Style) */}
      <section className="space-y-6">
        <div className="mx-auto max-w-2xl text-center">
          <span className="text-xs font-bold uppercase tracking-wider text-blue-700">
            Nền tảng vận hành thống nhất
          </span>
          <h2 className="mt-2 text-2xl font-extrabold tracking-tight text-slate-950 sm:text-3xl">
            Từ phát hiện bất thường đến kiểm chứng phục hồi trong một vòng lặp khép kín
          </h2>
          <p className="mt-2.5 text-sm leading-relaxed text-slate-600">
            Mỗi mô-đun đảm nhiệm một vai trò độc lập, loại bỏ điểm mù dữ liệu và bảo vệ an toàn
            tài chính ở mọi bước.
          </p>
        </div>

        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {MODULES.map((mod) => (
            <div
              key={mod.title}
              className="mc-card-lift rounded-2xl border border-slate-200 bg-white p-6 shadow-2xs hover:border-blue-300"
            >
              <div className="flex items-center justify-between gap-2">
                <span className="inline-flex h-10 w-10 items-center justify-center rounded-xl border border-blue-100 bg-blue-50 text-blue-700">
                  <svg
                    width="19"
                    height="19"
                    viewBox="0 0 24 24"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="1.8"
                    strokeLinecap="round"
                    strokeLinejoin="round"
                    aria-hidden="true"
                  >
                    {mod.icon}
                  </svg>
                </span>
                <span className="font-mono text-[11px] font-bold text-slate-400">{mod.tag}</span>
              </div>
              <h3 className="mt-4 text-base font-extrabold text-slate-900">{mod.title}</h3>
              <p className="mt-2 text-xs leading-relaxed text-slate-600">{mod.desc}</p>
            </div>
          ))}
        </div>
      </section>

      {/* 4. High-Contrast Dark-Navy 6-Agent Loop Banner */}
      <section className="relative overflow-hidden rounded-3xl border border-slate-800 bg-[#0B1220] p-7 text-white shadow-xl sm:p-10">
        <div
          className="pointer-events-none absolute -right-24 -top-24 h-72 w-72 rounded-full bg-blue-600/20 blur-3xl"
          aria-hidden="true"
        />
        <div
          className="pointer-events-none absolute -bottom-24 -left-24 h-72 w-72 rounded-full bg-emerald-500/15 blur-3xl"
          aria-hidden="true"
        />

        <div className="relative flex flex-wrap items-end justify-between gap-4">
          <div className="max-w-2xl">
            <span className="inline-flex items-center gap-2 rounded-full border border-blue-400/30 bg-blue-500/15 px-3 py-1 text-[11px] font-bold text-blue-200">
              KIẾN TRÚC 6 AGENT KHÉP KÍN
            </span>
            <h2 className="mt-3 text-2xl font-extrabold tracking-tight text-white sm:text-3xl">
              Quan sát toàn bộ luồng suy luận &amp; hành động trên Agent Console
            </h2>
            <p className="mt-2 text-sm leading-relaxed text-slate-300">
              Mọi lệnh gọi Gemini LLM, công cụ đọc sổ cái, quyết định Policy và kết quả kiểm chứng
              đều được ghi vết đầy đủ, hỗ trợ tua lại (Replay) và xuất JSON kiểm toán.
            </p>
          </div>
          <Link
            href="/demo?tab=agent-console&source=mission-control"
            className="mc-card-lift inline-flex items-center gap-2 rounded-xl bg-white px-5 py-3 text-sm font-bold text-slate-950 hover:bg-blue-50"
          >
            Mở Bản đồ 6 Agent →
          </Link>
        </div>

        {/* Clean Horizontal 6-Node Animated Flow */}
        <div className="relative mt-7 grid gap-2.5 sm:grid-cols-2 lg:grid-cols-6">
          {[
            { n: "01", name: "Supervisor", sub: "Điều phối", dot: "bg-emerald-400" },
            { n: "02", name: "AI Planner", sub: "Gemini LLM", dot: "bg-violet-400" },
            { n: "03", name: "Tool Gateway", sub: "Đọc sổ cái", dot: "bg-sky-400" },
            { n: "04", name: "Policy Engine", sub: "Kiểm soát", dot: "bg-amber-400" },
            { n: "05", name: "Executor", sub: "Idempotent", dot: "bg-rose-400" },
            { n: "06", name: "Verifier", sub: "PASSED ✓", dot: "bg-teal-400" },
          ].map((node) => (
            <div
              key={node.n}
              className="rounded-xl border border-slate-700/80 bg-slate-900/80 p-3.5 backdrop-blur-xs"
            >
              <div className="flex items-center justify-between text-[11px] font-mono text-slate-400">
                <span>STEP {node.n}</span>
                <span className={`h-2 w-2 rounded-full ${node.dot}`} />
              </div>
              <div className="mt-2 text-sm font-bold text-white">{node.name}</div>
              <div className="mt-0.5 text-xs text-slate-400">{node.sub}</div>
            </div>
          ))}
        </div>
      </section>

      {/* 5. Clean Executive Portal Footer Band */}
      <section className="rounded-3xl border border-slate-200 bg-white p-6 shadow-xs sm:p-8">
        <div className="flex flex-wrap items-center justify-between gap-2 pb-5 border-b border-slate-100">
          <div>
            <h2 className="text-lg font-extrabold text-slate-900">
              Bắt đầu khám phá hệ sinh thái FinResolve AI
            </h2>
            <p className="text-xs text-slate-500">
              Chọn đúng phân hệ bạn muốn trình diễn cho Ban Giám Khảo.
            </p>
          </div>
          <a
            href="http://localhost:3100/live"
            target="_blank"
            rel="noreferrer"
            className="text-xs font-bold text-rose-700 hover:underline"
          >
            Mở phòng FinShop LIVE (:3100/live) ↗
          </a>
        </div>

        <div className="mt-5 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          {PORTALS.map((p) => (
            <Link
              key={p.href}
              href={p.href}
              className="mc-card-lift group flex flex-col justify-between rounded-xl border border-slate-200 bg-slate-50/50 p-4 hover:border-blue-400 hover:bg-white"
            >
              <div>
                <span className="inline-block rounded-full border border-blue-200 bg-blue-50 px-2.5 py-0.5 text-[10px] font-bold text-blue-800">
                  {p.badge}
                </span>
                <div className="mt-2.5 text-sm font-extrabold text-slate-900 group-hover:text-blue-700">
                  {p.label}
                </div>
                <p className="mt-1 text-xs leading-relaxed text-slate-600">{p.sub}</p>
              </div>
              <div className="mt-3 text-xs font-bold text-blue-700">Truy cập ngay →</div>
            </Link>
          ))}
        </div>
      </section>
    </div>
  );
}
