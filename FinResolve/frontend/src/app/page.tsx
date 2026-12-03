import Link from "next/link";

const SIX_AGENTS = [
  {
    step: "01",
    name: "Supervisor",
    role: "Điều phối & Hàng đợi",
    desc: "Tiếp nhận sự kiện bất đồng bộ (HTTP 202), phân luồng công việc và quản lý ngân sách phiên.",
    iconBg: "bg-emerald-50 text-emerald-700 border-emerald-200",
    accent: "from-emerald-500 to-teal-500",
    icon: (
      <>
        <circle cx="5" cy="12" r="2.5" />
        <circle cx="19" cy="6" r="2.5" />
        <circle cx="19" cy="18" r="2.5" />
        <path d="m7.3 11 9.4-4.2M7.3 13l9.4 4.2" />
      </>
    ),
  },
  {
    step: "02",
    name: "AI Planner",
    role: "Gemini LLM Reasoning",
    desc: "Lập kế hoạch điều tra nhiều bước, tự động đối chiếu chéo giả thuyết từ dữ liệu thực tế.",
    iconBg: "bg-violet-50 text-violet-700 border-violet-200",
    accent: "from-violet-600 to-indigo-500",
    icon: <path d="m12 3 2.3 6.7L21 12l-6.7 2.3L12 21l-2.3-6.7L3 12l6.7-2.3Z" />,
  },
  {
    step: "03",
    name: "Tool Gateway",
    role: "Công cụ đọc Read-Only",
    desc: "Truy vấn sổ cái thanh toán, đơn hàng, lịch sử hoàn tiền và tồn kho trong phạm vi cho phép.",
    iconBg: "bg-blue-50 text-blue-700 border-blue-200",
    accent: "from-blue-600 to-sky-500",
    icon: <path d="m5 7 5 5-5 5m8 0h6" />,
  },
  {
    step: "04",
    name: "Policy Engine",
    role: "Kiểm soát & Chống gian lận",
    desc: "Chặn hoàn tiền trùng, phát hiện biên lai sửa số tiền, vô hiệu hóa Prompt Injection.",
    iconBg: "bg-amber-50 text-amber-700 border-amber-200",
    accent: "from-amber-500 to-orange-500",
    icon: (
      <>
        <path d="m12 3 8 3v6c0 5-8 9-8 9s-8-4-8-9V6Z" />
        <path d="m9 12 2 2 4-4" />
      </>
    ),
  },
  {
    step: "05",
    name: "Action Executor",
    role: "Thực thi Idempotent",
    desc: "Chỉ thực thi sau khi có phê duyệt tường minh, bảo đảm tuyệt đối không trừ/hoàn tiền trùng.",
    iconBg: "bg-rose-50 text-rose-700 border-rose-200",
    accent: "from-rose-500 to-pink-500",
    icon: <path d="M2 12h4l3-7 4 14 3-7h6" />,
  },
  {
    step: "06",
    name: "Verifier",
    role: "Kiểm chứng hậu điều kiện",
    desc: "Đọc ngược trạng thái sau commit — hồ sơ chỉ được đóng RESOLVED khi kiểm chứng PASSED.",
    iconBg: "bg-teal-50 text-teal-700 border-teal-200",
    accent: "from-teal-500 to-emerald-500",
    icon: (
      <>
        <circle cx="12" cy="12" r="9" />
        <path d="m8.5 12.2 2.3 2.3 4.7-4.8" />
      </>
    ),
  },
] as const;

const PORTALS = [
  {
    href: "/experience",
    tag: "Admin · Vận hành",
    tagCls: "bg-indigo-50 text-indigo-800 border-indigo-200",
    accent: "from-indigo-600 to-blue-600",
    title: "Không gian vận hành (Admin)",
    desc: "Tổng quan vận hành, việc cần xử lý, quản lý sự cố, bản đồ giám sát FinShop LIVE & báo cáo.",
    cta: "Mở trang Admin →",
  },
  {
    href: "/demo?tab=mission-control",
    tag: "Live Demo · Ban Giám Khảo",
    tagCls: "bg-blue-50 text-blue-800 border-blue-200",
    accent: "from-blue-600 to-sky-500",
    title: "AI Mission Control",
    desc: "Chạy 20 kịch bản tình huống & 4 kịch bản bơm lỗi trực tiếp vào phòng FinShop LIVE bằng 1 cú bấm.",
    cta: "Mở Mission Control →",
  },
  {
    href: "/demo?tab=agent-console&source=mission-control",
    tag: "Observability · 6 Agent",
    tagCls: "bg-emerald-50 text-emerald-800 border-emerald-200",
    accent: "from-emerald-500 to-teal-500",
    title: "Agent Console",
    desc: "Quan sát bản đồ tương tác 6 Agent chạy động, nhật ký thực thi, công cụ, bằng chứng & Replay.",
    cta: "Mở Agent Console →",
  },
  {
    href: "/policies",
    tag: "Policy Registry",
    tagCls: "bg-amber-50 text-amber-800 border-amber-200",
    accent: "from-amber-500 to-orange-500",
    title: "Kho chính sách & Quy tắc",
    desc: "Tra cứu bộ quy tắc kiểm soát rủi ro tài chính, hạn mức hoàn tiền & hàng rào an toàn AI.",
    cta: "Xem Kho chính sách →",
  },
] as const;

function LiveArchitecturePreview() {
  return (
    <div className="relative overflow-hidden rounded-2xl border border-slate-800 bg-[#0B1220] p-5 text-slate-100 shadow-2xl">
      {/* Ambient top glow */}
      <div
        className="pointer-events-none absolute -top-24 right-0 h-56 w-56 rounded-full bg-blue-600/25 blur-3xl"
        aria-hidden="true"
      />
      <div
        className="pointer-events-none absolute -bottom-24 left-0 h-56 w-56 rounded-full bg-emerald-500/20 blur-3xl"
        aria-hidden="true"
      />

      {/* Top terminal bar */}
      <div className="relative flex items-center justify-between border-b border-slate-800/90 pb-3">
        <div className="flex items-center gap-2">
          <span className="h-2.5 w-2.5 rounded-full bg-rose-400/90" />
          <span className="h-2.5 w-2.5 rounded-full bg-amber-400/90" />
          <span className="h-2.5 w-2.5 rounded-full bg-emerald-400/90" />
          <span className="ml-2 font-mono text-[11px] font-semibold text-slate-300">
            finresolve.closed-loop.live
          </span>
        </div>
        <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-500/40 bg-emerald-500/15 px-2.5 py-0.5 text-[10px] font-bold text-emerald-300">
          <span className="mc-pulse-dot h-1.5 w-1.5 rounded-full bg-emerald-400 text-emerald-400" />
          LIVE GUARDIAN
        </span>
      </div>

      {/* Animated SVG Closed-Loop 6-Agent Topology */}
      <div className="relative mt-4 rounded-xl border border-slate-800/80 bg-slate-950/70 p-3">
        <svg viewBox="0 0 460 190" className="h-auto w-full" role="img" aria-label="Luồng 6 Agent khép kín">
          <defs>
            <linearGradient id="hero-edge-blue" x1="0%" y1="0%" x2="100%" y2="0%">
              <stop offset="0%" stopColor="#38bdf8" />
              <stop offset="100%" stopColor="#818cf8" />
            </linearGradient>
            <linearGradient id="hero-edge-emerald" x1="0%" y1="0%" x2="100%" y2="0%">
              <stop offset="0%" stopColor="#34d399" />
              <stop offset="100%" stopColor="#38bdf8" />
            </linearGradient>
          </defs>

          {/* Subtle dot grid */}
          <g fill="#334155" opacity="0.45">
            {[24, 64, 104, 144, 184, 224, 264, 304, 344, 384, 424].map((x) =>
              [22, 62, 102, 142, 178].map((y) => <circle key={`${x}-${y}`} cx={x} cy={y} r="1" />),
            )}
          </g>

          {/* Animated connecting paths */}
          <path
            id="p1"
            d="M124 44 L174 44"
            fill="none"
            stroke="url(#hero-edge-blue)"
            strokeWidth="2"
            className="mc-flow-connector"
          />
          <path
            id="p2"
            d="M286 44 L336 44"
            fill="none"
            stroke="url(#hero-edge-blue)"
            strokeWidth="2"
            className="mc-flow-connector"
          />
          <path
            id="p3"
            d="M392 70 L392 118"
            fill="none"
            stroke="#f59e0b"
            strokeWidth="2"
            className="mc-flow-connector"
          />
          <path
            id="p4"
            d="M336 144 L286 144"
            fill="none"
            stroke="#fb7185"
            strokeWidth="2"
            className="mc-flow-connector"
          />
          <path
            id="p5"
            d="M174 144 L124 144"
            fill="none"
            stroke="url(#hero-edge-emerald)"
            strokeWidth="2"
            className="mc-flow-connector"
          />

          {/* Glowing moving orbs */}
          {[
            { path: "M124 44 L174 44", fill: "#38bdf8", begin: "0s" },
            { path: "M286 44 L336 44", fill: "#a78bfa", begin: "0.4s" },
            { path: "M392 70 L392 118", fill: "#fbbf24", begin: "0.8s" },
            { path: "M336 144 L286 144", fill: "#fb7185", begin: "1.2s" },
            { path: "M174 144 L124 144", fill: "#34d399", begin: "1.6s" },
          ].map((orb, idx) => (
            <g key={idx}>
              <circle r="5.5" fill={orb.fill} opacity="0.35">
                <animateMotion dur="1.9s" begin={orb.begin} repeatCount="indefinite" path={orb.path} />
              </circle>
              <circle r="2.8" fill="#ffffff">
                <animateMotion dur="1.9s" begin={orb.begin} repeatCount="indefinite" path={orb.path} />
              </circle>
            </g>
          ))}

          {/* Top Row Nodes */}
          {[
            { x: 14, y: 18, label: "1. Supervisor", sub: "Điều phối", stroke: "#10b981", dot: "#34d399" },
            { x: 174, y: 18, label: "2. AI Planner", sub: "Gemini LLM", stroke: "#8b5cf6", dot: "#a78bfa" },
            { x: 336, y: 18, label: "3. Tool Gateway", sub: "Read-Only", stroke: "#3b82f6", dot: "#60a5fa" },
            { x: 336, y: 118, label: "4. Policy Engine", sub: "Kiểm soát", stroke: "#f59e0b", dot: "#fbbf24" },
            { x: 174, y: 118, label: "5. Executor", sub: "Idempotent", stroke: "#f43f5e", dot: "#fb7185" },
            { x: 14, y: 118, label: "6. Verifier", sub: "PASSED ✓", stroke: "#14b8a6", dot: "#2dd4bf" },
          ].map((n) => (
            <g key={n.label}>
              <rect
                x={n.x}
                y={n.y}
                width="110"
                height="52"
                rx="10"
                fill="#111b2e"
                stroke={n.stroke}
                strokeWidth="1.2"
                strokeOpacity="0.7"
              />
              <circle cx={n.x + 12} cy={n.y + 18} r="3.2" fill={n.dot} />
              <text
                x={n.x + 21}
                y={n.y + 21}
                fill="#f8fafc"
                fontSize="10.5"
                fontWeight="700"
                fontFamily="system-ui, sans-serif"
              >
                {n.label}
              </text>
              <text
                x={n.x + 12}
                y={n.y + 39}
                fill="#94a3b8"
                fontSize="9.5"
                fontFamily="system-ui, sans-serif"
              >
                {n.sub}
              </text>
            </g>
          ))}
        </svg>
      </div>

      {/* Live Trace Proof Rows */}
      <div className="relative mt-3.5 space-y-2 text-[11px]">
        <div className="flex items-center justify-between gap-2 rounded-lg border border-slate-800 bg-slate-900/75 px-3 py-2">
          <span className="flex items-center gap-2 text-slate-200">
            <span className="h-2 w-2 rounded-full bg-rose-400" />
            <strong>FinShop LIVE</strong> · Phát hiện đơn đã trả tiền chưa đồng bộ
          </span>
          <span className="font-mono text-[10px] text-sky-300">HTTP Read-Only</span>
        </div>
        <div className="flex items-center justify-between gap-2 rounded-lg border border-slate-800 bg-slate-900/75 px-3 py-2">
          <span className="flex items-center gap-2 text-slate-200">
            <span className="h-2 w-2 rounded-full bg-violet-400" />
            <strong>Gemini Planner</strong> · Đối chiếu sổ cái thật → Đề xuất duyệt
          </span>
          <span className="font-mono text-[10px] text-amber-300">WAITING_APPROVAL</span>
        </div>
        <div className="flex items-center justify-between gap-2 rounded-lg border border-emerald-500/30 bg-emerald-500/10 px-3 py-2">
          <span className="flex items-center gap-2 text-emerald-200">
            <span className="h-2 w-2 rounded-full bg-emerald-400" />
            <strong>Independent Verifier</strong> · Đọc ngược sau commit khớp 100%
          </span>
          <span className="rounded bg-emerald-500/25 px-1.5 py-0.5 font-mono text-[10px] font-bold text-emerald-300">
            VERIFIED ✓
          </span>
        </div>
      </div>
    </div>
  );
}

export default function HomePage() {
  return (
    <div className="space-y-10 pb-8">
      {/* Asymmetric 2-Column Executive Hero */}
      <section className="mc-hero-surface rounded-3xl border border-blue-200/80 p-6 shadow-sm sm:p-9 lg:p-11">
        <div className="mc-shimmer-bar" aria-hidden="true" />
        <div className="grid items-center gap-8 lg:grid-cols-12">
          <div className="space-y-5 lg:col-span-6">
            <div className="flex flex-wrap items-center gap-2">
              <span className="inline-flex items-center gap-2 rounded-full border border-blue-200 bg-blue-50/90 px-3.5 py-1 text-xs font-bold tracking-wide text-blue-800 shadow-2xs">
                <span className="mc-pulse-dot h-2 w-2 rounded-full bg-emerald-500 text-emerald-500" />
                FINRESOLVE AI · MULTI-AGENT GUARDIAN
              </span>
              <span className="rounded-full border border-emerald-200 bg-emerald-50/90 px-3 py-1 text-xs font-semibold text-emerald-800">
                Live Gemini LLM
              </span>
            </div>

            <h1 className="text-3xl font-extrabold tracking-tight text-slate-950 sm:text-[2.6rem] sm:leading-[1.13]">
              Tự động phát hiện &amp; khôi phục{" "}
              <span className="bg-gradient-to-r from-blue-700 via-indigo-600 to-emerald-600 bg-clip-text text-transparent">
                sự cố thanh toán
              </span>{" "}
              thời gian thực
            </h1>

            <p className="text-[15px] leading-relaxed text-slate-600">
              Hệ thống <strong>6 Agent chuyên biệt</strong> giám sát cửa hàng Livestream qua kết nối
              Read-Only, điều tra bằng Gemini LLM dựa trên bằng chứng sổ cái thật, dừng tại chốt phê
              duyệt con người và kiểm chứng hậu điều kiện độc lập sau khi thực thi.
            </p>

            <div className="flex flex-wrap items-center gap-3 pt-1">
              <Link
                href="/demo?tab=mission-control"
                className="mc-cta-shine inline-flex items-center gap-2 rounded-xl px-5 py-3 text-sm font-bold text-white shadow-md"
              >
                ⚡ Trải nghiệm Mission Control
              </Link>
              <Link
                href="/experience"
                className="mc-card-lift inline-flex items-center gap-2 rounded-xl border border-slate-300 bg-white px-5 py-3 text-sm font-bold text-slate-900 hover:border-blue-500 hover:text-blue-800"
              >
                Trang Admin (/experience) →
              </Link>
              <a
                href="http://localhost:3100/live"
                target="_blank"
                rel="noreferrer"
                className="mc-card-lift inline-flex items-center gap-2 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm font-bold text-rose-700 hover:bg-rose-100"
              >
                <span className="mc-pulse-dot h-2 w-2 rounded-full bg-rose-500 text-rose-500" />
                FinShop LIVE ↗
              </a>
            </div>

            <div className="flex flex-wrap items-center gap-x-5 gap-y-2 pt-2 text-xs font-semibold text-slate-600">
              <span className="inline-flex items-center gap-1.5">
                <span className="text-emerald-600">✓</span> Không chạm DB cửa hàng
              </span>
              <span className="inline-flex items-center gap-1.5">
                <span className="text-emerald-600">✓</span> Chặn biên lai giả &amp; Prompt Injection
              </span>
              <span className="inline-flex items-center gap-1.5">
                <span className="text-emerald-600">✓</span> Verifier đọc ngược sau commit
              </span>
            </div>
          </div>

          <div className="lg:col-span-6">
            <LiveArchitecturePreview />
          </div>
        </div>
      </section>

      {/* Why FinResolve AI Wins — Side-by-Side Comparison */}
      <section className="grid gap-4 lg:grid-cols-2">
        <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-2xs">
          <div className="inline-flex items-center gap-2 rounded-full border border-rose-200 bg-rose-50 px-3 py-1 text-[11px] font-bold text-rose-700">
            Cách làm truyền thống · Chatbot / Script rời rạc
          </div>
          <h2 className="mt-3 text-lg font-extrabold text-slate-900">
            Rủi ro cao khi xử lý sự cố tài chính tự động
          </h2>
          <ul className="mt-4 space-y-2.5 text-xs leading-relaxed text-slate-600">
            <li className="flex items-start gap-2.5">
              <span className="mt-0.5 font-bold text-rose-500">✕</span>
              <span>
                Tin vào ảnh/văn bản biên lai khách gửi hoặc bị thao túng bởi câu lệnh{" "}
                <strong>Prompt Injection</strong> ép hoàn tiền.
              </span>
            </li>
            <li className="flex items-start gap-2.5">
              <span className="mt-0.5 font-bold text-rose-500">✕</span>
              <span>
                Chạy script trực tiếp vào DB kinh doanh, dễ gây <strong>hoàn tiền lặp</strong> hoặc
                lệch tồn kho khi bùng đơn Livestream.
              </span>
            </li>
            <li className="flex items-start gap-2.5">
              <span className="mt-0.5 font-bold text-rose-500">✕</span>
              <span>
                Thực thi xong là đóng ticket ngay — không có lớp kiểm chứng hậu điều kiện độc lập.
              </span>
            </li>
          </ul>
        </div>

        <div className="relative overflow-hidden rounded-2xl border border-blue-200 bg-gradient-to-br from-blue-50/70 via-white to-emerald-50/50 p-6 shadow-xs">
          <span className="absolute inset-x-0 top-0 h-1 bg-gradient-to-r from-blue-600 via-indigo-500 to-emerald-500" />
          <div className="inline-flex items-center gap-2 rounded-full border border-emerald-200 bg-emerald-50 px-3 py-1 text-[11px] font-bold text-emerald-800">
            ✓ Kiến trúc FinResolve AI · Closed-Loop 6-Agent
          </div>
          <h2 className="mt-3 text-lg font-extrabold text-slate-900">
            An toàn tài chính tuyệt đối — Minh bạch từng mili-giây
          </h2>
          <ul className="mt-4 space-y-2.5 text-xs leading-relaxed text-slate-700">
            <li className="flex items-start gap-2.5">
              <span className="mt-0.5 font-bold text-emerald-600">✓</span>
              <span>
                Mọi lời khai là <strong>UNTRUSTED_CLAIM</strong> — Gemini Planner bắt buộc đối chiếu
                chéo sổ cái &amp; lịch sử hoàn tiền thật trước khi đề xuất.
              </span>
            </li>
            <li className="flex items-start gap-2.5">
              <span className="mt-0.5 font-bold text-emerald-600">✓</span>
              <span>
                Giám sát cửa hàng Livestream qua <strong>Zero-Trust HTTP Read-Only</strong>, hành
                động tài chính luôn dừng ở <strong>Hộp thư phê duyệt</strong> và chạy Idempotent.
              </span>
            </li>
            <li className="flex items-start gap-2.5">
              <span className="mt-0.5 font-bold text-emerald-600">✓</span>
              <span>
                <strong>Independent Verifier</strong> đọc ngược trạng thái sau commit — hồ sơ chỉ
                chuyển <strong>RESOLVED</strong> khi kiểm chứng đạt <strong>PASSED</strong>.
              </span>
            </li>
          </ul>
        </div>
      </section>

      {/* 6-Agent Architecture Showcase */}
      <section className="rounded-3xl border border-slate-200 bg-white p-6 shadow-xs sm:p-8">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <span className="text-xs font-bold uppercase tracking-wider text-blue-700">
              Kiến trúc đa tác tử khép kín
            </span>
            <h2 className="mt-1 text-2xl font-extrabold tracking-tight text-slate-900">
              6 Agent chuyên biệt phối hợp có kiểm soát
            </h2>
          </div>
          <Link
            href="/demo?tab=agent-console&source=mission-control"
            className="mc-card-lift inline-flex items-center gap-1.5 rounded-lg border border-blue-200 bg-blue-50 px-3.5 py-2 text-xs font-bold text-blue-800 hover:bg-blue-100"
          >
            Xem bản đồ 6 Agent trực tiếp →
          </Link>
        </div>

        <div className="mt-6 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {SIX_AGENTS.map((agent) => (
            <div
              key={agent.step}
              className="mc-card-lift relative overflow-hidden rounded-2xl border border-slate-200/90 bg-slate-50/40 p-5 hover:border-blue-300 hover:bg-white"
            >
              <span className={`absolute inset-x-0 top-0 h-1 bg-gradient-to-r ${agent.accent}`} />
              <div className="flex items-center justify-between gap-2">
                <span
                  className={`inline-flex h-10 w-10 items-center justify-center rounded-xl border ${agent.iconBg}`}
                >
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
                    {agent.icon}
                  </svg>
                </span>
                <span className="font-mono text-xs font-extrabold text-slate-300">
                  STEP {agent.step}
                </span>
              </div>
              <div className="mt-3.5 text-base font-extrabold text-slate-900">{agent.name}</div>
              <div className="mt-0.5 text-xs font-semibold text-blue-700">{agent.role}</div>
              <p className="mt-2 text-xs leading-relaxed text-slate-600">{agent.desc}</p>
            </div>
          ))}
        </div>
      </section>

      {/* Quick Portal Directory */}
      <section className="rounded-3xl border border-slate-200 bg-white p-6 shadow-xs sm:p-8">
        <div className="mb-5 flex flex-wrap items-end justify-between gap-2">
          <div>
            <span className="text-xs font-bold uppercase tracking-wider text-blue-700">
              Cổng truy cập nhanh cho Ban Giám Khảo
            </span>
            <h2 className="mt-1 text-2xl font-extrabold tracking-tight text-slate-900">
              Khám phá toàn bộ hệ sinh thái FinResolve AI
            </h2>
          </div>
        </div>

        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          {PORTALS.map((portal) => (
            <Link
              key={portal.href}
              href={portal.href}
              className="mc-card-lift group relative flex flex-col justify-between overflow-hidden rounded-2xl border border-slate-200 bg-slate-50/40 p-5 hover:border-blue-400 hover:bg-white"
            >
              <span className={`absolute inset-x-0 top-0 h-1 bg-gradient-to-r ${portal.accent}`} />
              <div>
                <span
                  className={`inline-block rounded-full border px-2.5 py-0.5 text-[10px] font-bold ${portal.tagCls}`}
                >
                  {portal.tag}
                </span>
                <h3 className="mt-3 text-base font-extrabold text-slate-900 group-hover:text-blue-800">
                  {portal.title}
                </h3>
                <p className="mt-1.5 text-xs leading-relaxed text-slate-600">{portal.desc}</p>
              </div>
              <div className="mt-5 text-xs font-bold text-blue-700 transition-transform group-hover:translate-x-1">
                {portal.cta}
              </div>
            </Link>
          ))}
        </div>
      </section>
    </div>
  );
}
