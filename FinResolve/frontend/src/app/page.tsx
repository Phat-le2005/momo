import Link from "next/link";
import { SystemArchitectureShowcase } from "@/components/home/SystemArchitectureShowcase";

const FINSHOP_LIVE_URL =
  (process.env.NEXT_PUBLIC_FINSHOP_URL ?? "http://localhost:3100").replace(/\/+$/, "") + "/live";

const PORTALS = [
  {
    href: "/experience",
    tag: "Admin · Vận hành",
    title: "Không gian vận hành",
    desc: "Giám sát cửa hàng, quản lý sự cố, việc cần duyệt và báo cáo.",
    external: false,
  },
  {
    href: "/demo?tab=mission-control",
    tag: "Demo trực tiếp",
    title: "AI Mission Control",
    desc: "Chạy kịch bản mẫu & sự cố FinShop LIVE trong một chạm.",
    external: false,
  },
  {
    href: "/demo?tab=agent-console&source=mission-control",
    tag: "6 Agent · Replay",
    title: "Agent Console",
    desc: "Bản đồ đa tác tử, nhật ký công cụ, bằng chứng và kiểm toán.",
    external: false,
  },
  {
    href: FINSHOP_LIVE_URL,
    tag: "Stripe Sandbox",
    title: "FinShop LIVE",
    desc: "Cửa hàng Livestream mua sắm và thanh toán thực tế.",
    external: true,
  },
] as const;

function OrbitalVerificationVisual() {
  return (
    <div className="relative overflow-hidden rounded-3xl border border-[#5B174D] bg-gradient-to-br from-[#17102A] via-[#3A0A3B] to-[#8F0057] p-6 text-white shadow-2xl">
      <div
        className="pointer-events-none absolute -right-16 -top-16 h-56 w-56 rounded-full bg-[#D82D8B]/30 blur-3xl"
        aria-hidden="true"
      />
      <div
        className="pointer-events-none absolute -bottom-20 -left-16 h-56 w-56 rounded-full bg-[#28A9F4]/20 blur-3xl"
        aria-hidden="true"
      />

      <div className="relative flex items-center justify-between text-[11px]">
        <span className="font-mono font-bold tracking-wider text-pink-200">
          FINRESOLVE / VERIFIED CORE
        </span>
        <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-400/40 bg-emerald-500/15 px-2.5 py-0.5 font-bold text-emerald-300">
          <span className="mc-pulse-dot h-1.5 w-1.5 rounded-full bg-emerald-400 text-emerald-400" />
          0 UNSAFE EFFECTS
        </span>
      </div>

      <div className="relative my-3 flex items-center justify-center">
        <svg
          viewBox="0 0 280 280"
          className="h-52 w-52 sm:h-60 sm:w-60"
          role="img"
          aria-label="Biểu tượng vòng lặp xác minh FinResolve AI"
        >
          <defs>
            <linearGradient id="momo-core-grad" x1="0%" y1="0%" x2="100%" y2="100%">
              <stop offset="0%" stopColor="#EC4899" />
              <stop offset="55%" stopColor="#A50064" />
              <stop offset="100%" stopColor="#28A9F4" />
            </linearGradient>
          </defs>

          <g className="mc-orbit-cw">
            <circle cx="140" cy="140" r="122" fill="none" stroke="#F472B6" strokeOpacity="0.24" strokeWidth="1" />
            <circle cx="262" cy="140" r="4.5" fill="#F9A8D4" />
            <circle cx="52" cy="56" r="3.5" fill="#38BDF8" />
          </g>
          <g className="mc-orbit-ccw">
            <circle
              cx="140"
              cy="140"
              r="96"
              fill="none"
              stroke="#F9A8D4"
              strokeOpacity="0.32"
              strokeWidth="1.1"
              strokeDasharray="4 4"
            />
            <circle cx="140" cy="44" r="4" fill="#FFFFFF" />
            <circle cx="208" cy="208" r="4" fill="#34D399" />
          </g>
          <circle cx="140" cy="140" r="72" fill="none" stroke="#FFFFFF" strokeOpacity="0.22" strokeWidth="1" />

          <circle
            cx="140"
            cy="140"
            r="56"
            fill="url(#momo-core-grad)"
            stroke="#F9A8D4"
            strokeOpacity="0.65"
            strokeWidth="2"
          />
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
    <div className="min-h-screen bg-[#FAF9FC] text-[#161326]">
      {/* Minimal Sticky Header */}
      <header className="sticky top-0 z-40 border-b border-[#E7E3EF]/90 bg-white/85 backdrop-blur-md">
        <div className="mx-auto flex max-w-6xl items-center justify-between gap-4 px-5 py-3.5 sm:px-8">
          <Link href="/" className="fr-brand">
            <span aria-hidden="true" className="fr-brand-mark">
              FR
            </span>
            <span>
              FinResolve<span className="fr-brand-extension"> AI</span>
            </span>
          </Link>

          <nav
            aria-label="Điều hướng trang chủ"
            className="hidden items-center gap-7 text-sm font-medium text-[#5C5770] md:flex"
          >
            <a href="#he-thong-hoat-dong" className="transition-colors hover:text-[#161326]">
              Kiến trúc hệ thống
            </a>
            <a href="#cong-truy-cap" className="transition-colors hover:text-[#161326]">
              Cổng trải nghiệm
            </a>
            <Link href="/policies" className="transition-colors hover:text-[#161326]">
              Kho chính sách
            </Link>
          </nav>

          <div className="flex items-center gap-2.5">
            <a
              href={FINSHOP_LIVE_URL}
              target="_blank"
              rel="noreferrer"
              className="hidden rounded-lg px-3 py-2 text-xs font-semibold text-[#5C5770] transition-colors hover:bg-[#F4F1F8] hover:text-[#161326] sm:inline-flex"
            >
              FinShop LIVE ↗
            </a>
            <Link
              href="/demo?tab=mission-control"
              className="inline-flex items-center rounded-lg bg-[#A50064] px-4 py-2 text-xs font-semibold text-white transition-colors hover:bg-[#880052]"
            >
              Mở Demo
            </Link>
          </div>
        </div>
      </header>

      {/* 1. HERO — Signature MoMo Orbital Visual + Clean Copy */}
      <section className="mc-momo-hero border-b border-[#E7E3EF]">
        <div className="mc-momo-bar" aria-hidden="true" />
        <div className="mx-auto grid max-w-6xl items-center gap-10 px-5 py-14 sm:px-8 lg:grid-cols-12 lg:py-20">
          <div className="lp-fade-up space-y-5 lg:col-span-7">
            <div className="flex flex-wrap items-center gap-2">
              <span className="inline-flex items-center rounded-full bg-gradient-to-r from-[#A50064] to-[#D82D8B] px-3.5 py-1 text-xs font-bold text-white shadow-xs">
                MoMo Tech Contest 2026
              </span>
              <span className="rounded-full border border-[#F0CBE0] bg-[#FFF5FA] px-3 py-1 text-xs font-semibold text-[#8F0057]">
                Đội thi Gehihi-404
              </span>
            </div>

            <h1 className="text-4xl font-extrabold tracking-[-0.035em] text-[#161326] sm:text-5xl sm:leading-[1.12]">
              <span className="bg-gradient-to-r from-[#8F0057] via-[#C21875] to-[#A50064] bg-clip-text text-transparent">
                FinResolve AI
              </span>{" "}
              — Xử lý sự cố thanh toán có kiểm chứng
            </h1>

            <p className="max-w-xl text-base leading-relaxed text-[#5C5770]">
              Nền tảng AI đa tác tử tự động giám sát giao dịch, điều tra dựa trên bằng chứng sổ
              cái, giữ chốt phê duyệt con người và xác minh kết quả sau xử lý.
            </p>

            <div className="flex flex-wrap items-center gap-3 pt-2">
              <Link
                href="/demo?tab=mission-control"
                className="mc-momo-cta inline-flex items-center gap-2 rounded-xl px-5 py-3 text-sm font-bold text-white shadow-md"
              >
                Trải nghiệm AI Mission Control →
              </Link>
              <Link
                href="/experience"
                className="lp-card inline-flex items-center gap-2 rounded-xl border border-[#DDD6EA] bg-white px-5 py-3 text-sm font-bold text-[#161326] hover:text-[#8F0057]"
              >
                Trang Admin →
              </Link>
              <a
                href={FINSHOP_LIVE_URL}
                target="_blank"
                rel="noreferrer"
                className="inline-flex items-center gap-2 px-2.5 py-3 text-sm font-semibold text-[#5C5770] transition-colors hover:text-[#A50064]"
              >
                <span className="mc-pulse-dot h-2 w-2 rounded-full bg-rose-500 text-rose-500" />
                FinShop LIVE ↗
              </a>
            </div>
          </div>

          <div className="lp-fade-up lg:col-span-5">
            <OrbitalVerificationVisual />
          </div>
        </div>
      </section>

      {/* 2. INTERACTIVE ARCHITECTURE & AGENTIC AI FLOW */}
      <SystemArchitectureShowcase />

      {/* 3. QUICK PORTAL ACCESS */}
      <section id="cong-truy-cap" className="border-t border-[#E7E3EF] bg-white">
        <div className="mx-auto max-w-6xl px-5 py-14 sm:px-8">
          <div className="flex flex-wrap items-end justify-between gap-4">
            <div>
              <p className="text-xs font-bold uppercase tracking-wider text-[#A50064]">
                Cổng trải nghiệm
              </p>
              <h2 className="mt-1.5 text-2xl font-bold tracking-tight text-[#161326]">
                Khám phá hệ thống thực tế
              </h2>
            </div>
            <Link
              href="/policies"
              className="text-sm font-semibold text-[#A50064] transition-colors hover:text-[#880052] hover:underline"
            >
              Xem Kho chính sách →
            </Link>
          </div>

          <div className="mt-7 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            {PORTALS.map((portal) => {
              const body = (
                <>
                  <div>
                    <span className="inline-block rounded-full bg-[#FDF1F7] px-2.5 py-0.5 text-[11px] font-semibold text-[#8F0057]">
                      {portal.tag}
                    </span>
                    <h3 className="mt-3 text-base font-bold text-[#161326] transition-colors group-hover:text-[#A50064]">
                      {portal.title}
                    </h3>
                    <p className="mt-1.5 text-sm leading-relaxed text-[#5C5770]">{portal.desc}</p>
                  </div>
                  <div className="mt-5 text-xs font-semibold text-[#A50064]">
                    {portal.external ? "Mở cửa hàng ↗" : "Truy cập →"}
                  </div>
                </>
              );

              return portal.external ? (
                <a
                  key={portal.title}
                  href={portal.href}
                  target="_blank"
                  rel="noreferrer"
                  className="lp-card group flex flex-col justify-between rounded-2xl border border-[#E7E3EF] bg-[#FAF9FC] p-5 hover:bg-white"
                >
                  {body}
                </a>
              ) : (
                <Link
                  key={portal.title}
                  href={portal.href}
                  className="lp-card group flex flex-col justify-between rounded-2xl border border-[#E7E3EF] bg-[#FAF9FC] p-5 hover:bg-white"
                >
                  {body}
                </Link>
              );
            })}
          </div>
        </div>
      </section>

      {/* Clean Footer */}
      <footer className="border-t border-[#E7E3EF] bg-[#FAF9FC]">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-3 px-5 py-6 text-xs text-[#5C5770] sm:px-8">
          <span>
            <strong className="font-semibold text-[#161326]">FinResolve AI</strong> · Đội thi
            Gehihi-404 · MoMo Tech Contest 2026
          </span>
          <div className="flex items-center gap-4">
            <Link href="/policies" className="hover:text-[#A50064]">
              Kho chính sách
            </Link>
            <Link href="/experience/operations" className="hover:text-[#A50064]">
              Quản trị hệ thống
            </Link>
          </div>
        </div>
      </footer>
    </div>
  );
}
