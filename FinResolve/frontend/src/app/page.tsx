import Link from "next/link";

const FINSHOP_LIVE_URL =
  (process.env.NEXT_PUBLIC_FINSHOP_URL ?? "http://localhost:3100").replace(/\/+$/, "") + "/live";

const PROBLEM_STATS = [
  {
    value: "24+ tỷ",
    title: "Giao dịch không tiền mặt",
    source: "Việt Nam · 9T/2026 · NHNN",
  },
  {
    value: "500.000+",
    title: "Doanh nghiệp và tiểu thương",
    source: "Hệ sinh thái MoMo",
  },
  {
    value: "~29.000",
    title: "Giao dịch bất thường / ngày",
    source: "Được MoMo phát hiện",
  },
] as const;

const SOLUTION_PHASES = [
  {
    phase: "01. PHÁT HIỆN & BẢO VỆ",
    headerCls: "bg-[#FBE7F1] text-[#8F0057] border-[#F3C5DC]",
    items: [
      {
        en: "Observe",
        vi: "Phát hiện",
        desc: "Nhận diện bất thường, sai lệch trạng thái theo thời gian thực.",
        dot: "bg-[#D82D8B]",
      },
      {
        en: "Protect",
        vi: "Bảo vệ",
        desc: "Kiểm soát thao tác có nguy cơ tài chính & chặn gian lận.",
        dot: "bg-[#A50064]",
      },
    ],
  },
  {
    phase: "02. ĐIỀU TRA & XỬ LÝ",
    headerCls: "bg-[#EEF2FF] text-[#1E3A8A] border-[#C7D2FE]",
    items: [
      {
        en: "Investigate",
        vi: "Điều tra",
        desc: "Đa tác tử đối chiếu dữ liệu sổ cái & bằng chứng thực tế.",
        dot: "bg-[#4F46E5]",
      },
      {
        en: "Recover",
        vi: "Xử lý",
        desc: "Đề xuất, phê duyệt con người và thực thi Idempotent.",
        dot: "bg-[#28A9F4]",
      },
    ],
  },
  {
    phase: "03. KIỂM CHỨNG & MINH BẠCH",
    headerCls: "bg-[#ECFDF5] text-[#065F46] border-[#A7F3D0]",
    items: [
      {
        en: "Verify",
        vi: "Kiểm chứng",
        desc: "Đọc ngược xác minh trạng thái nghiệp vụ sau khi xử lý.",
        dot: "bg-[#10B981]",
      },
      {
        en: "Explain",
        vi: "Giải thích",
        desc: "Minh bạch quyết định, dấu vết kiểm toán & bằng chứng.",
        dot: "bg-[#0D9488]",
      },
    ],
  },
] as const;

const ABLATION_DATA = [
  { label: "E0", sub: "Tắt Gemini", all: 80.4, llm: 0.0 },
  { label: "E2", sub: "Gemini · Tắt Replan", all: 87.6, llm: 41.2 },
  { label: "E1", sub: "Gemini + Dynamic Replan", all: 92.8, llm: 70.6 },
] as const;

const INNOVATIONS = [
  {
    num: "01",
    title: "Adaptive Intelligence",
    sub: "Thông minh đúng lúc",
    desc: "Tự chọn Fast Path (0 lượt LLM) hoặc Agentic Path tùy độ phức tạp hồ sơ.",
    metric: "96/100",
    metricText: "ca nghiệp vụ lõi qua Fast Path",
    accent: "from-[#A50064] to-[#D82D8B]",
    pillCls: "bg-[#FFF0F7] text-[#A50064]",
  },
  {
    num: "02",
    title: "Dynamic Replanning",
    sub: "Thích ứng bằng chứng mới",
    desc: "Tự điều chỉnh kế hoạch điều tra dựa trên kết quả công cụ & thông tin còn thiếu.",
    metric: "+29,4%",
    metricText: "Task Success nhóm LLM (41,2% → 70,6%)",
    accent: "from-[#7C3AED] to-[#4F46E5]",
    pillCls: "bg-violet-50 text-violet-800",
  },
  {
    num: "03",
    title: "Verified Resolution",
    sub: "Khép kín vòng xử lý",
    desc: "Điều tra → Đề xuất → Kiểm soát → Thực thi → Xác minh trạng thái sau commit.",
    metric: "91,3%",
    metricText: "khôi phục được xác minh (63/69 lượt)",
    accent: "from-[#0D7A52] to-[#10B981]",
    pillCls: "bg-emerald-50 text-emerald-800",
  },
  {
    num: "04",
    title: "Resource-aware AI",
    sub: "Điều phối tài nguyên AI",
    desc: "Gateway định tuyến model, quản lý quota, token và fallback ổn định.",
    metric: "−88,8%",
    metricText: "P95 đường LLM (64,81s → 7,26s · $0.089)",
    accent: "from-[#1D4ED8] to-[#28A9F4]",
    pillCls: "bg-sky-50 text-sky-800",
  },
] as const;

const ROADMAP = [
  {
    year: "2026",
    stage: "HIỆN TẠI",
    title: "Payment Resolution",
    points: ["Điều tra sai lệch thanh toán", "Đồng bộ trạng thái đơn hàng", "Đề xuất hoàn tiền & xác minh"],
    foot: "Chuẩn hóa xử lý sự cố",
    bar: "bg-[#A50064]",
  },
  {
    year: "2027",
    stage: "PILOT",
    title: "Payment Operations",
    points: ["Đối soát giao dịch định kỳ", "Mở rộng quy trình hoàn tiền", "Hỗ trợ khiếu nại thanh toán"],
    foot: "Thử nghiệm cùng merchant",
    bar: "bg-[#D82D8B]",
  },
  {
    year: "2028",
    stage: "SCALE-UP",
    title: "Risk & Dispute",
    points: ["Điều tra giao dịch bất thường", "Hỗ trợ tranh chấp giao dịch", "Multi-tenant · RBAC · Worker Pool"],
    foot: "Mở rộng đa merchant",
    bar: "bg-[#7C3AED]",
  },
  {
    year: "2029",
    stage: "TẦM NHÌN",
    title: "Financial Operations AI",
    points: ["Vận hành tài chính đa tổ chức", "Điều phối liên hệ thống", "Enterprise API · Auto-scaling"],
    foot: "Mở rộng toàn hệ sinh thái",
    bar: "bg-[#1D4ED8]",
  },
] as const;

const PORTALS = [
  {
    href: "/experience",
    badge: "Admin · Vận hành",
    badgeCls: "bg-[#FFF0F7] text-[#A50064] border-[#F5C2DC]",
    title: "Không gian vận hành (Admin)",
    desc: "Tổng quan vận hành, việc cần xử lý, sự cố, giám sát FinShop LIVE & báo cáo.",
  },
  {
    href: "/demo?tab=mission-control",
    badge: "Live Demo · 1 chạm",
    badgeCls: "bg-blue-50 text-blue-800 border-blue-200",
    title: "AI Mission Control",
    desc: "20 kịch bản tình huống & 4 kịch bản bơm lỗi trực tiếp vào phòng FinShop LIVE.",
  },
  {
    href: "/demo?tab=agent-console&source=mission-control",
    badge: "6 Agent · Replay",
    badgeCls: "bg-emerald-50 text-emerald-800 border-emerald-200",
    title: "Agent Console",
    desc: "Bản đồ tương tác 6 Agent chạy động, nhật ký thực thi, công cụ & bằng chứng.",
  },
  {
    href: "/policies",
    badge: "Policy Registry",
    badgeCls: "bg-amber-50 text-amber-800 border-amber-200",
    title: "Kho chính sách & Quy tắc",
    desc: "Quy tắc kiểm soát rủi ro tài chính, hạn mức hoàn tiền & phòng thủ Prompt Injection.",
  },
] as const;

function OrbitalVerificationVisual() {
  return (
    <div className="relative overflow-hidden rounded-3xl border border-[#5B174D] bg-gradient-to-br from-[#0F1638] via-[#3A0A3B] to-[#8F0057] p-6 text-white shadow-2xl">
      <div
        className="pointer-events-none absolute -right-16 -top-16 h-56 w-56 rounded-full bg-[#D82D8B]/30 blur-3xl"
        aria-hidden="true"
      />
      <div
        className="pointer-events-none absolute -bottom-20 -left-16 h-56 w-56 rounded-full bg-[#28A9F4]/25 blur-3xl"
        aria-hidden="true"
      />

      {/* Top Tag */}
      <div className="relative flex items-center justify-between text-[11px]">
        <span className="font-mono font-bold tracking-wider text-pink-200">
          FINRESOLVE / VERIFIED CORE
        </span>
        <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-400/40 bg-emerald-500/15 px-2.5 py-0.5 font-bold text-emerald-300">
          <span className="mc-pulse-dot h-1.5 w-1.5 rounded-full bg-emerald-400 text-emerald-400" />
          0 UNSAFE EFFECTS
        </span>
      </div>

      {/* Concentric Orbit Graphic (Inspired by Slide 10) */}
      <div className="relative my-3 flex items-center justify-center">
        <svg viewBox="0 0 280 280" className="h-56 w-56 sm:h-64 sm:w-64" role="img" aria-label="Biểu tượng vòng lặp xác minh FinResolve AI">
          <defs>
            <linearGradient id="momo-core-grad" x1="0%" y1="0%" x2="100%" y2="100%">
              <stop offset="0%" stopColor="#EC4899" />
              <stop offset="55%" stopColor="#A50064" />
              <stop offset="100%" stopColor="#28A9F4" />
            </linearGradient>
          </defs>

          {/* Outer rotating orbits */}
          <g className="mc-orbit-cw">
            <circle cx="140" cy="140" r="122" fill="none" stroke="#F472B6" strokeOpacity="0.24" strokeWidth="1" />
            <circle cx="262" cy="140" r="4.5" fill="#F9A8D4" />
            <circle cx="52" cy="56" r="3.5" fill="#38BDF8" />
          </g>
          <g className="mc-orbit-ccw">
            <circle cx="140" cy="140" r="96" fill="none" stroke="#F9A8D4" strokeOpacity="0.32" strokeWidth="1.1" strokeDasharray="4 4" />
            <circle cx="140" cy="44" r="4" fill="#FFFFFF" />
            <circle cx="208" cy="208" r="4" fill="#34D399" />
          </g>
          <circle cx="140" cy="140" r="72" fill="none" stroke="#FFFFFF" strokeOpacity="0.22" strokeWidth="1" />

          {/* Glowing center verified medallion */}
          <circle cx="140" cy="140" r="56" fill="url(#momo-core-grad)" stroke="#F9A8D4" strokeOpacity="0.65" strokeWidth="2" />
          <path
            d="M116 142 L133 159 L167 123"
            fill="none"
            stroke="#FFFFFF"
            strokeWidth="7"
            strokeLinecap="round"
            strokeLinejoin="round"
          />
        </svg>
      </div>

      <div className="relative text-center font-mono text-[11px] font-bold tracking-[0.2em] text-pink-200/90">
        EVIDENCE · ACTION · VERIFICATION
      </div>

      {/* Real Benchmark Proof Pills from Slide 7 */}
      <div className="relative mt-4 grid grid-cols-3 gap-2 text-center">
        <div className="rounded-xl border border-white/15 bg-white/10 px-2 py-2.5 backdrop-blur-xs">
          <div className="text-lg font-extrabold text-white">95.5%</div>
          <div className="text-[10px] font-medium text-pink-100/90">Task Success</div>
        </div>
        <div className="rounded-xl border border-white/15 bg-white/10 px-2 py-2.5 backdrop-blur-xs">
          <div className="text-lg font-extrabold text-emerald-300">91.3%</div>
          <div className="text-[10px] font-medium text-pink-100/90">Verified Recovery</div>
        </div>
        <div className="rounded-xl border border-white/15 bg-white/10 px-2 py-2.5 backdrop-blur-xs">
          <div className="text-lg font-extrabold text-sky-300">−88.8%</div>
          <div className="text-[10px] font-medium text-pink-100/90">P95 Latency</div>
        </div>
      </div>
    </div>
  );
}

export default function HomePage() {
  return (
    <div className="space-y-10 pb-12">
      {/* 1. HERO — MoMo Tech Contest 2026 Identity */}
      <section className="mc-momo-hero rounded-3xl border border-[#F2C6DF] p-6 shadow-sm sm:p-10">
        <div className="mc-momo-bar" aria-hidden="true" />
        <div className="grid items-center gap-8 lg:grid-cols-12">
          <div className="space-y-5 lg:col-span-7">
            <div className="flex flex-wrap items-center gap-2">
              <span className="inline-flex items-center gap-2 rounded-full bg-gradient-to-r from-[#A50064] to-[#D82D8B] px-4 py-1 text-xs font-bold tracking-wide text-white shadow-xs">
                MoMo Tech Contest 2026
              </span>
              <span className="rounded-full border border-[#F2C6DF] bg-[#FFF5FA] px-3 py-1 text-xs font-semibold text-[#8F0057]">
                Đội thi: Gehihi-404
              </span>
            </div>

            <p className="text-xs font-medium italic text-slate-500">
              Imagine The Future Workspace – Human centered ✦ AI powered
            </p>

            <div>
              <h1 className="text-4xl font-black tracking-tight sm:text-5xl">
                <span className="bg-gradient-to-r from-[#8F0057] via-[#C21875] to-[#A50064] bg-clip-text text-transparent">
                  FinResolve
                </span>{" "}
                <span className="text-[#28A9F4]">AI</span>
              </h1>
              {/* Signature Wave Underline from Slide 1 */}
              <svg viewBox="0 0 280 14" className="mt-1.5 h-3.5 w-64" aria-hidden="true">
                <defs>
                  <linearGradient id="momo-wave" x1="0%" y1="0%" x2="100%" y2="0%">
                    <stop offset="0%" stopColor="#D82D8B" stopOpacity="0.2" />
                    <stop offset="45%" stopColor="#D82D8B" />
                    <stop offset="80%" stopColor="#28A9F4" />
                    <stop offset="100%" stopColor="#28A9F4" stopOpacity="0.15" />
                  </linearGradient>
                </defs>
                <path
                  d="M4 9 C 75 1, 165 15, 276 4"
                  fill="none"
                  stroke="url(#momo-wave)"
                  strokeWidth="4.5"
                  strokeLinecap="round"
                />
              </svg>
            </div>

            <p className="text-lg font-extrabold text-[#0F1638] sm:text-xl">
              Explainable Agentic AI for Financial Incident Resolution
            </p>

            <p className="max-w-2xl text-sm leading-relaxed text-slate-600 sm:text-[15px]">
              Nền tảng AI đa tác tử tự động <strong>phát hiện, điều tra dựa trên bằng chứng</strong>,
              giữ chốt phê duyệt con người và <strong>kiểm chứng hậu điều kiện</strong> cho các sự cố
              sai lệch thanh toán thời gian thực.
            </p>

            <div className="flex flex-wrap items-center gap-2">
              {["Agentic AI", "Multi-Agent", "Explainable AI", "Human-in-the-loop"].map((pill) => (
                <span
                  key={pill}
                  className="rounded-full border border-[#EED2E7] bg-[#FBF2F8] px-3 py-1 text-xs font-bold text-[#5C164E]"
                >
                  {pill}
                </span>
              ))}
            </div>

            <div className="flex flex-wrap items-center gap-3 pt-2">
              <Link
                href="/demo?tab=mission-control"
                className="mc-momo-cta inline-flex items-center gap-2 rounded-xl px-6 py-3.5 text-sm font-bold text-white shadow-md"
              >
                ⚡ Trải nghiệm AI Mission Control
              </Link>
              <Link
                href="/experience"
                className="mc-card-lift inline-flex items-center gap-2 rounded-xl border border-slate-300 bg-white px-5 py-3.5 text-sm font-bold text-[#0F1638] hover:border-[#D82D8B] hover:text-[#A50064]"
              >
                Trang Admin (/experience) →
              </Link>
              <a
                href={FINSHOP_LIVE_URL}
                target="_blank"
                rel="noreferrer"
                className="mc-card-lift inline-flex items-center gap-2 rounded-xl border border-sky-200 bg-sky-50 px-4 py-3.5 text-sm font-bold text-sky-800 hover:bg-sky-100"
              >
                <span className="mc-pulse-dot h-2 w-2 rounded-full bg-rose-500 text-rose-500" />
                FinShop LIVE ↗
              </a>
            </div>
          </div>

          <div className="lg:col-span-5">
            <OrbitalVerificationVisual />
          </div>
        </div>
      </section>

      {/* 2. PROBLEM STATEMENT (Slide 2) */}
      <section className="rounded-3xl border border-slate-200 bg-white p-6 shadow-xs sm:p-8">
        <div className="flex flex-wrap items-end justify-between gap-2">
          <div>
            <span className="text-xs font-bold uppercase tracking-wider text-[#A50064]">
              Bài toán thực tế · Thanh toán số tăng trưởng
            </span>
            <h2 className="mt-1 text-2xl font-extrabold tracking-tight text-[#0F1638]">
              Áp lực vận hành ngày càng lớn khi dữ liệu phân tán giữa các hệ thống
            </h2>
          </div>
        </div>

        <div className="mt-5 grid gap-4 sm:grid-cols-3">
          {PROBLEM_STATS.map((stat) => (
            <div
              key={stat.value}
              className="mc-card-lift rounded-2xl border border-[#F5C6D6] bg-gradient-to-br from-[#FFF5F8] to-white p-5 text-center"
            >
              <div className="text-3xl font-black tracking-tight text-[#D82D8B]">{stat.value}</div>
              <div className="mt-1.5 text-sm font-bold text-slate-900">{stat.title}</div>
              <div className="mt-0.5 text-xs text-slate-500">{stat.source}</div>
            </div>
          ))}
        </div>

        {/* Visual Pain-Point Flow from Slide 2 */}
        <div className="mt-5 grid items-center gap-4 rounded-2xl border border-slate-200/90 bg-slate-50/70 p-5 lg:grid-cols-12">
          <div className="flex flex-wrap items-center justify-center gap-2.5 lg:col-span-7">
            <div className="rounded-xl border border-rose-200 bg-white px-4 py-3 text-center shadow-2xs">
              <div className="text-xs font-bold text-slate-500">Khách hàng</div>
              <div className="mt-0.5 text-base font-extrabold text-orange-600">250.000 ₫</div>
            </div>
            <span className="font-bold text-blue-500">→</span>
            <div className="rounded-xl border border-emerald-200 bg-emerald-50/70 px-4 py-3 text-center shadow-2xs">
              <div className="text-xs font-bold text-slate-600">Thanh toán</div>
              <div className="mt-0.5 text-base font-extrabold text-emerald-700">Thành công ✓</div>
            </div>
            <span className="inline-flex h-7 w-7 items-center justify-center rounded-full bg-rose-100 text-xs font-black text-rose-600">
              ✕
            </span>
            <div className="rounded-xl border border-amber-200 bg-amber-50/70 px-4 py-3 text-center shadow-2xs">
              <div className="text-xs font-bold text-slate-600">Đơn hàng</div>
              <div className="mt-0.5 text-base font-extrabold text-amber-700">Đang chờ</div>
            </div>
          </div>

          <div className="space-y-1.5 lg:col-span-5">
            <div className="text-xs font-extrabold uppercase tracking-wide text-rose-700">
              Sai lệch trạng thái — 4 thách thức cốt lõi
            </div>
            <div className="grid grid-cols-2 gap-1.5 text-xs text-slate-700">
              <span className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 font-medium">
                1. Dữ liệu phân tán
              </span>
              <span className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 font-medium">
                2. Đối soát phức tạp
              </span>
              <span className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 font-medium">
                3. Rủi ro xử lý lặp
              </span>
              <span className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 font-medium">
                4. Kiểm chứng sau xử lý
              </span>
            </div>
          </div>
        </div>
      </section>

      {/* 3. SOLUTION OVERVIEW — 3 Phases · 6 Stages (Slide 3) */}
      <section className="rounded-3xl border border-slate-200 bg-white p-6 shadow-xs sm:p-8">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <span className="text-xs font-bold uppercase tracking-wider text-[#A50064]">
              Tổng quan giải pháp
            </span>
            <h2 className="mt-1 text-2xl font-extrabold tracking-tight text-[#0F1638]">
              Từ sai lệch thanh toán đến kết quả được kiểm chứng
            </h2>
          </div>
          <Link
            href="/demo?tab=agent-console&source=mission-control"
            className="text-xs font-bold text-[#A50064] hover:underline"
          >
            Xem bản đồ 6 Agent trực tiếp →
          </Link>
        </div>

        <div className="mt-6 grid gap-4 lg:grid-cols-3">
          {SOLUTION_PHASES.map((group) => (
            <div
              key={group.phase}
              className="rounded-2xl border border-slate-200 bg-slate-50/50 p-4"
            >
              <div
                className={`rounded-lg border px-3 py-1.5 text-center text-xs font-extrabold tracking-wide ${group.headerCls}`}
              >
                {group.phase}
              </div>
              <div className="mt-3 grid grid-cols-2 gap-2.5">
                {group.items.map((item) => (
                  <div
                    key={item.en}
                    className="mc-card-lift rounded-xl border border-slate-200/90 bg-white p-3.5 shadow-2xs"
                  >
                    <div className="flex items-center gap-1.5">
                      <span className={`h-2 w-2 rounded-full ${item.dot}`} />
                      <span className="text-sm font-extrabold text-[#0F1638]">{item.en}</span>
                    </div>
                    <div className="mt-0.5 text-xs font-bold text-[#A50064]">{item.vi}</div>
                    <p className="mt-1.5 text-[11px] leading-relaxed text-slate-600">{item.desc}</p>
                  </div>
                ))}
              </div>
            </div>
          ))}
        </div>

        {/* Motto Banner from Slide 3 */}
        <div className="mt-5 flex flex-wrap items-center justify-between gap-3 rounded-2xl bg-[#1A3359] px-5 py-4 text-white">
          <div className="flex items-center gap-3">
            <span className="h-9 w-1.5 rounded-full bg-gradient-to-b from-[#D82D8B] via-[#8B5CF6] to-[#28A9F4]" />
            <div>
              <div className="text-sm font-extrabold sm:text-base">
                Không chỉ phát hiện sự cố — Khép kín vòng đời xử lý.
              </div>
              <div className="text-xs text-blue-200">
                Evidence-driven · Safety-first · Verifiable Resolution
              </div>
            </div>
          </div>
          <span className="rounded-full border border-white/20 bg-white/10 px-3 py-1 text-xs font-bold text-pink-200">
            AI đề xuất — Con người kiểm soát — Verifier xác nhận
          </span>
        </div>
      </section>

      {/* 4. BENCHMARK & INNOVATION (Slide 7 + Slide 8 — Real Experimental Data) */}
      <section className="grid gap-5 lg:grid-cols-12">
        {/* Left: Real Ablation Study Chart (Slide 7) */}
        <div className="rounded-3xl border border-slate-200 bg-white p-6 shadow-xs lg:col-span-5">
          <div className="flex items-center justify-between gap-2">
            <div>
              <span className="text-xs font-bold uppercase tracking-wider text-[#A50064]">
                Thực nghiệm 204 lượt kiểm thử
              </span>
              <h2 className="mt-1 text-lg font-extrabold text-[#0F1638]">
                Đóng góp AI · Ablation Study
              </h2>
            </div>
            <span className="rounded-full bg-[#FFF0F7] px-3 py-1 text-xs font-extrabold text-[#A50064]">
              +12.4 điểm %
            </span>
          </div>

          <p className="mt-1.5 text-xs text-slate-500">
            100 ca × 3 cấu hình = 300 lượt đánh giá (Toàn tập n=97 &amp; Nhóm cần LLM n=17).
          </p>

          <div className="mt-6 space-y-4">
            {ABLATION_DATA.map((row) => (
              <div key={row.label} className="space-y-1.5">
                <div className="flex items-center justify-between text-xs">
                  <span className="font-extrabold text-slate-900">
                    {row.label}{" "}
                    <span className="font-medium text-slate-500">· {row.sub}</span>
                  </span>
                  <span className="font-mono text-[11px] font-bold text-[#A50064]">
                    LLM: {row.llm}%
                  </span>
                </div>
                <div className="space-y-1">
                  <div className="flex items-center gap-2">
                    <div className="h-2.5 flex-1 overflow-hidden rounded-full bg-slate-100">
                      <div
                        className="h-full rounded-full bg-slate-400"
                        style={{ width: `${row.all}%` }}
                      />
                    </div>
                    <span className="w-11 text-right font-mono text-[11px] font-semibold text-slate-600">
                      {row.all}%
                    </span>
                  </div>
                  <div className="flex items-center gap-2">
                    <div className="h-2.5 flex-1 overflow-hidden rounded-full bg-[#FCE7F3]">
                      <div
                        className="h-full rounded-full bg-gradient-to-r from-[#A50064] to-[#D82D8B]"
                        style={{ width: `${Math.max(row.llm, 2)}%` }}
                      />
                    </div>
                    <span className="w-11 text-right font-mono text-[11px] font-bold text-[#A50064]">
                      {row.llm}%
                    </span>
                  </div>
                </div>
              </div>
            ))}
          </div>

          <div className="mt-5 flex items-center gap-4 border-t border-slate-100 pt-3 text-[11px] text-slate-500">
            <span className="inline-flex items-center gap-1.5">
              <span className="h-2.5 w-2.5 rounded-full bg-slate-400" /> Toàn tập (n=97)
            </span>
            <span className="inline-flex items-center gap-1.5">
              <span className="h-2.5 w-2.5 rounded-full bg-[#A50064]" /> Nhóm LLM (n=17)
            </span>
          </div>
        </div>

        {/* Right: 4 Innovation Pillars (Slide 8) */}
        <div className="grid gap-3.5 sm:grid-cols-2 lg:col-span-7">
          {INNOVATIONS.map((inn) => (
            <div
              key={inn.num}
              className="mc-card-lift relative flex flex-col justify-between overflow-hidden rounded-2xl border border-slate-200 bg-white p-5 shadow-2xs"
            >
              <span className={`absolute inset-x-0 top-0 h-1 bg-gradient-to-r ${inn.accent}`} />
              <div>
                <div className="flex items-center justify-between">
                  <span className="text-sm font-extrabold text-[#0F1638]">{inn.title}</span>
                  <span className="font-mono text-xs font-bold text-slate-400">{inn.num}</span>
                </div>
                <div className="text-xs font-semibold text-[#A50064]">{inn.sub}</div>
                <p className="mt-1.5 text-xs leading-relaxed text-slate-600">{inn.desc}</p>
              </div>
              <div className={`mt-3.5 flex items-baseline gap-2 rounded-xl px-3 py-2 ${inn.pillCls}`}>
                <span className="text-lg font-black">{inn.metric}</span>
                <span className="text-[11px] font-semibold">{inn.metricText}</span>
              </div>
            </div>
          ))}
        </div>
      </section>

      {/* 5. ROADMAP 2026 -> 2029 (Slide 9) */}
      <section className="rounded-3xl border border-slate-200 bg-white p-6 shadow-xs sm:p-8">
        <div>
          <span className="text-xs font-bold uppercase tracking-wider text-[#A50064]">
            Impact &amp; Scalability · 2026 → 2029
          </span>
          <h2 className="mt-1 text-2xl font-extrabold tracking-tight text-[#0F1638]">
            Từ xử lý sự cố thanh toán đến nền tảng vận hành tài chính thông minh
          </h2>
        </div>

        <div className="mt-6 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          {ROADMAP.map((r) => (
            <div
              key={r.year}
              className="mc-card-lift flex flex-col justify-between rounded-2xl border border-slate-200 bg-slate-50/50 p-4"
            >
              <div>
                <div className="flex items-center justify-between">
                  <span className="text-xl font-black text-[#0F1638]">{r.year}</span>
                  <span className="rounded-full bg-white px-2.5 py-0.5 text-[10px] font-extrabold text-[#A50064] shadow-2xs">
                    {r.stage}
                  </span>
                </div>
                <div className={`mt-2 h-1.5 w-full rounded-full ${r.bar}`} />
                <div className="mt-3 text-sm font-extrabold text-slate-900">{r.title}</div>
                <ul className="mt-2 space-y-1 text-xs text-slate-600">
                  {r.points.map((pt) => (
                    <li key={pt} className="flex items-start gap-1.5">
                      <span className="text-[#D82D8B]">•</span>
                      <span>{pt}</span>
                    </li>
                  ))}
                </ul>
              </div>
              <div className="mt-4 border-t border-slate-200/80 pt-2.5 text-center text-[11px] font-bold text-[#8F0057]">
                {r.foot}
              </div>
            </div>
          ))}
        </div>
      </section>

      {/* 6. QUICK PORTAL LAUNCHER & TEAM FOOTER */}
      <section className="rounded-3xl border border-[#F2C6DF] bg-gradient-to-br from-[#FFF5FA] via-white to-[#F4F8FF] p-6 shadow-xs sm:p-8">
        <div className="flex flex-wrap items-center justify-between gap-2 pb-5 border-b border-[#F2D5E6]">
          <div>
            <h2 className="text-lg font-extrabold text-[#0F1638]">
              Khám phá hệ thống thực tế FinResolve AI
            </h2>
            <p className="text-xs text-slate-600">
              One AI Platform. Multiple Financial Operations. Verified Decisions.
            </p>
          </div>
          <a
            href={FINSHOP_LIVE_URL}
            target="_blank"
            rel="noreferrer"
            className="text-xs font-bold text-[#A50064] hover:underline"
          >
            Mở phòng FinShop LIVE ↗
          </a>
        </div>

        <div className="mt-5 grid gap-3.5 sm:grid-cols-2 lg:grid-cols-4">
          {PORTALS.map((p) => (
            <Link
              key={p.href}
              href={p.href}
              className="mc-card-lift group flex flex-col justify-between rounded-2xl border border-slate-200 bg-white p-4 hover:border-[#D82D8B]"
            >
              <div>
                <span
                  className={`inline-block rounded-full border px-2.5 py-0.5 text-[10px] font-bold ${p.badgeCls}`}
                >
                  {p.badge}
                </span>
                <div className="mt-2.5 text-sm font-extrabold text-[#0F1638] group-hover:text-[#A50064]">
                  {p.title}
                </div>
                <p className="mt-1 text-xs leading-relaxed text-slate-600">{p.desc}</p>
              </div>
              <div className="mt-3 text-xs font-bold text-[#A50064]">Mở ngay →</div>
            </Link>
          ))}
        </div>

        <div className="mt-6 flex flex-wrap items-center justify-between gap-2 border-t border-[#F2D5E6] pt-4 text-xs text-slate-500">
          <span>
            <strong className="text-[#A50064]">Đội thi Gehihi-404</strong> · Lư Hồng Phúc · Lê Thanh
            Phát · Nguyễn Hữu Tri
          </span>
          <span>MoMo Tech Contest 2026 · TP. Hồ Chí Minh</span>
        </div>
      </section>
    </div>
  );
}
