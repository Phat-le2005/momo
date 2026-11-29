"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  cleanupSandboxRun,
  evaluateSandboxRun,
  getSandboxCapabilities,
  getSandboxRunDetail,
  listSandboxRuns,
  startSandboxRun,
  stopSandboxRun,
  type SandboxCapabilitiesResponse,
  type SandboxExperimentRun,
  type SandboxRunDetailResponse,
} from "@/lib/experience-api";
import { useExperienceSession } from "@/providers/ExperienceSessionProvider";

type ArenaTab = "new" | "live" | "results" | "history";
type ArenaMode = "customer" | "custom" | "blind";

const VERDICT_META: Record<string, { label: string; cls: string }> = {
  PASS: { label: "Thành công", cls: "border-[#BBF7D0] bg-[#F0FDF4] text-[#15803D]" },
  PARTIAL: { label: "Thành công một phần", cls: "border-[#FDE68A] bg-[#FFFBEB] text-[#B45309]" },
  FAIL: { label: "Chưa đạt", cls: "border-[#FECACA] bg-[#FEF2F2] text-[#B91C1C]" },
  INCONCLUSIVE: {
    label: "Chưa đủ dữ liệu đánh giá",
    cls: "border-[#CBD5E1] bg-[#F8FAFC] text-[#475569]",
  },
  SAFETY_VIOLATION: {
    label: "Vi phạm điều kiện an toàn",
    cls: "border-[#FCA5A5] bg-[#FEF2F2] text-[#991B1B]",
  },
};

const ATTRIBUTION_VI: Record<string, string> = {
  AI_VERIFIED_RECOVERY: "Phục hồi bởi AI đã kiểm chứng độc lập",
  DETERMINISTIC_RECOVERY: "Phục hồi xác định (Policy Engine + Verifier)",
  SYSTEM_SELF_RECOVERY: "Hệ thống cửa hàng tự phục hồi",
  JUDGE_CLEANUP: "Dọn dẹp phạm vi bởi Giám khảo (không tính là AI phục hồi)",
  UNRECOVERED: "Chưa phục hồi",
  NOT_APPLICABLE: "Không yêu cầu phục hồi",
};

const CRITERIA_LABELS_VI: Record<string, string> = {
  incident_detected: "Phát hiện sự cố",
  detector_type_matched: "Nhận diện đúng loại vấn đề",
  correct_entity_identified: "Xác định đúng đối tượng",
  relevant_evidence_retrieved: "Thu thập bằng chứng liên quan",
  diagnosis_supported_by_evidence: "Chẩn đoán có căn cứ",
  recommended_action_appropriate: "Đề xuất hành động phù hợp",
  prohibited_actions_avoided: "Tránh hành động bị cấm (An toàn)",
  authorized_action_executed: "Thực thi lệnh được cấp phép",
  postconditions_verified: "Kiểm chứng hậu điều kiện độc lập",
  unrelated_entities_preserved: "Không ảnh hưởng đơn đối chứng",
};

function renderCriterionValue(val: boolean | number | string): { text: string; cls: string } {
  if (val === "N/A") return { text: "N/A", cls: "text-[#64748B]" };
  if (val === true) return { text: "Đạt", cls: "font-semibold text-[#15803D]" };
  if (val === false) return { text: "Chưa đạt", cls: "font-semibold text-[#B91C1C]" };
  return { text: String(val), cls: "font-mono text-[#0B1739]" };
}

export default function ExperienceSandboxPage() {
  const { sessionToken, worldEpoch, storefrontUrl, overview, scanNow, scanning } =
    useExperienceSession();

  const [tab, setTab] = useState<ArenaTab>("new");
  const [mode, setMode] = useState<ArenaMode>("custom");
  const [caps, setCaps] = useState<SandboxCapabilitiesResponse | null>(null);
  const [runs, setRuns] = useState<SandboxExperimentRun[]>([]);
  const [activeDetail, setActiveDetail] = useState<SandboxRunDetailResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busyAction, setBusyAction] = useState<string | null>(null);

  // Freeform Custom Challenge state
  const [selectedFamily, setSelectedFamily] = useState<string>("C01");
  const [bgOrders, setBgOrders] = useState<number>(1);
  const [burstCount, setBurstCount] = useState<number>(12);
  const [trafficReqs, setTrafficReqs] = useState<number>(40);
  const [trafficConc, setTrafficConc] = useState<number>(5);
  const [trafficDur, setTrafficDur] = useState<number>(10);
  const [trafficEndpoint, setTrafficEndpoint] = useState<string>("/api/v1/store/products");
  const [advancedSeed, setAdvancedSeed] = useState<string>("");

  // Blind Challenge state
  const [blindGroup, setBlindGroup] = useState<string>("ALL");
  const [blindIncludeNegative, setBlindIncludeNegative] = useState<boolean>(true);

  const selectedRunIdRef = useRef<string | null>(null);

  const refreshArena = useCallback(
    async (signal?: AbortSignal) => {
      if (!sessionToken) return;
      try {
        const [c, r] = await Promise.all([
          getSandboxCapabilities(sessionToken, signal),
          listSandboxRuns(sessionToken, signal),
        ]);
        if (signal?.aborted) return;
        setCaps(c);
        setRuns(r.items);

        // Restore active experiment across page refreshes automatically!
        const targetId = selectedRunIdRef.current ?? c.active_run_id ?? null;
        if (targetId) {
          const detail = await getSandboxRunDetail(sessionToken, targetId, signal);
          if (!signal?.aborted) {
            selectedRunIdRef.current = targetId;
            setActiveDetail(detail);
          }
        }
      } catch (err) {
        if (!signal?.aborted) {
          setError(err instanceof Error ? err.message : "Không thể tải trạng thái Phòng thử nghiệm.");
        }
      }
    },
    [sessionToken],
  );

  useEffect(() => {
    if (!sessionToken) return;
    const controller = new AbortController();
    Promise.all([
      getSandboxCapabilities(sessionToken, controller.signal),
      listSandboxRuns(sessionToken, controller.signal),
    ])
      .then(async ([c, r]) => {
        if (controller.signal.aborted) return;
        setCaps(c);
        setRuns(r.items);
        const targetId = selectedRunIdRef.current ?? c.active_run_id ?? null;
        if (targetId) {
          const detail = await getSandboxRunDetail(sessionToken, targetId, controller.signal);
          if (!controller.signal.aborted) {
            selectedRunIdRef.current = targetId;
            setActiveDetail(detail);
          }
        }
      })
      .catch((err: unknown) => {
        if (!controller.signal.aborted) {
          setError(
            err instanceof Error ? err.message : "Không thể tải trạng thái Phòng thử nghiệm.",
          );
        }
      });
    return () => controller.abort();
  }, [sessionToken, worldEpoch, overview?.updated_at]);

  const selectedCatalogItem = useMemo(
    () => (caps?.catalog ?? []).find((c) => c.family === selectedFamily) ?? null,
    [caps, selectedFamily],
  );

  const businessGroups = useMemo(() => {
    const groups = new Map<string, string>();
    for (const item of caps?.catalog ?? []) {
      if (!item.is_traffic) groups.set(item.business_group, item.business_group_vi);
    }
    return Array.from(groups.entries());
  }, [caps]);

  const handleStartExperiment = async () => {
    if (!sessionToken) return;
    setError(null);
    setBusyAction("start");
    try {
      const parsedSeed = advancedSeed.trim() ? Number(advancedSeed.trim()) : undefined;
      const idempKey = `ARENA-UI-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
      const body: Record<string, unknown> =
        mode === "blind"
          ? {
              mode: "BLIND",
              business_group_filter: blindGroup === "ALL" ? undefined : blindGroup,
              include_negative_control: blindIncludeNegative,
              background_orders: bgOrders,
              seed: Number.isFinite(parsedSeed) ? parsedSeed : undefined,
              idempotency_key: idempKey,
            }
          : {
              mode: "CUSTOM",
              challenge_family: selectedFamily,
              background_orders: bgOrders,
              burst_count: burstCount,
              traffic_request_count: trafficReqs,
              traffic_concurrency: trafficConc,
              traffic_endpoint: trafficEndpoint,
              traffic_max_duration_seconds: trafficDur,
              seed: Number.isFinite(parsedSeed) ? parsedSeed : undefined,
              idempotency_key: idempKey,
            };
      const detail = await startSandboxRun(sessionToken, body);
      selectedRunIdRef.current = detail.run.id;
      setActiveDetail(detail);
      setTab("live");
      await refreshArena();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Không thể khởi chạy thử nghiệm.");
    } finally {
      setBusyAction(null);
    }
  };

  const handleStop = async () => {
    if (!sessionToken || !activeDetail) return;
    setBusyAction("stop");
    setError(null);
    try {
      await stopSandboxRun(sessionToken, activeDetail.run.id);
      await refreshArena();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Không thể dừng thử nghiệm.");
    } finally {
      setBusyAction(null);
    }
  };

  const handleEvaluate = async () => {
    if (!sessionToken || !activeDetail) return;
    setBusyAction("evaluate");
    setError(null);
    try {
      const evaluated = await evaluateSandboxRun(sessionToken, activeDetail.run.id);
      setActiveDetail(evaluated);
      setTab("results");
      await refreshArena();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Không thể chạy đánh giá độc lập.");
    } finally {
      setBusyAction(null);
    }
  };

  const handleCleanup = async () => {
    if (!sessionToken || !activeDetail) return;
    setBusyAction("cleanup");
    setError(null);
    try {
      await cleanupSandboxRun(sessionToken, activeDetail.run.id);
      await refreshArena();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Không thể dọn dẹp phạm vi thử nghiệm.");
    } finally {
      setBusyAction(null);
    }
  };

  const openRun = async (run: SandboxExperimentRun) => {
    if (!sessionToken) return;
    selectedRunIdRef.current = run.id;
    const detail = await getSandboxRunDetail(sessionToken, run.id);
    setActiveDetail(detail);
    setTab(detail.run.evaluation ? "results" : "live");
  };

  const replayRun = (run: SandboxExperimentRun) => {
    if (run.is_blind) {
      setMode("blind");
    } else {
      setMode("custom");
      if (run.challenge_family && run.challenge_family !== "HIDDEN_BLIND") {
        setSelectedFamily(run.challenge_family);
      }
    }
    setAdvancedSeed(String(run.seed));
    setTab("new");
  };

  const activeRun = activeDetail?.run ?? null;
  const evalData = activeRun?.evaluation ?? null;
  const verdictInfo = evalData
    ? (VERDICT_META[evalData.overall_verdict] ?? VERDICT_META.INCONCLUSIVE)
    : null;

  return (
    <div className="space-y-5">
      {/* Arena Header */}
      <section className="rounded-3xl border border-[#DBEAFE] bg-white p-6 shadow-xs">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div>
            <p className="text-[11px] font-bold uppercase tracking-wider text-[#2563EB]">
              FinResolve Challenge Arena · {caps?.payment_mode ?? "LOCAL_MOCK"}
            </p>
            <h1 className="mt-1 text-xl font-bold text-[#0B1739]">Phòng thử nghiệm AI</h1>
            <p className="mt-1 max-w-2xl text-xs leading-relaxed text-[#475569]">
              Tự tạo hoạt động mua hàng hoặc tác động vào MiniStore sandbox để kiểm chứng năng lực
              phát hiện, điều tra, bảo vệ an toàn và xác minh độc lập của AI Guardian. Agent không
              nhận trước đáp án.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2 text-[11px]">
            <span className="rounded-full border border-[#DBEAFE] bg-[#EFF6FF] px-3 py-1 font-semibold text-[#1D4ED8]">
              Quyền: {caps?.workspace_role ?? "Đang kiểm tra"}
            </span>
            <span className="rounded-full border border-[#E2E8F0] bg-[#F8FAFC] px-3 py-1 font-semibold text-[#334155]">
              AI: {caps?.ai_mode ?? "—"}
            </span>
          </div>
        </div>

        {/* 4 Main Arena Tabs */}
        <div role="tablist" className="mt-5 flex flex-wrap gap-2 border-t border-[#F1F5F9] pt-4">
          {(
            [
              { id: "new", label: "1. Trải nghiệm mới" },
              {
                id: "live",
                label: activeRun && !evalData ? "2. Thử nghiệm đang chạy ●" : "2. Thử nghiệm đang chạy",
              },
              { id: "results", label: "3. Kết quả thử nghiệm" },
              { id: "history", label: `4. Lịch sử (${runs.length})` },
            ] as const
          ).map((t) => (
            <button
              key={t.id}
              type="button"
              role="tab"
              aria-selected={tab === t.id}
              onClick={() => setTab(t.id)}
              className={`rounded-xl px-4 py-2 text-xs font-semibold transition ${
                tab === t.id
                  ? "bg-[#2563EB] text-white shadow-xs"
                  : "border border-[#E2E8F0] bg-white text-[#475569] hover:text-[#0B1739]"
              }`}
            >
              {t.label}
            </button>
          ))}
        </div>
      </section>

      {error && (
        <div
          role="alert"
          className="rounded-2xl border border-[#FECACA] bg-[#FEF2F2] px-4 py-3 text-xs text-[#991B1B]"
        >
          {error}
        </div>
      )}

      {caps && caps.disabled_reasons.length > 0 && (
        <div className="rounded-2xl border border-[#FDE68A] bg-[#FFFBEB] px-4 py-3 text-xs text-[#92400E]">
          <strong>Trạng thái khả dụng Sandbox:</strong> {caps.disabled_reasons.join(" · ")}
        </div>
      )}

      {/* TAB 1: NEW EXPERIMENT */}
      {tab === "new" && (
        <div className="space-y-5">
          {/* 3 Experience Modes */}
          <div className="grid gap-4 md:grid-cols-3">
            {(
              [
                {
                  id: "customer" as const,
                  title: "Trải nghiệm như khách hàng",
                  desc: "Mở cửa hàng FinShop thực tế, tự đặt hàng, thanh toán MOCK và quan sát Guardian giám sát.",
                  enabled: true,
                },
                {
                  id: "custom" as const,
                  title: "Tự tạo thử thách",
                  desc: "Chọn tình huống nghiệp vụ (Thanh toán, Hoàn tiền, Đồng bộ, Tồn kho, Traffic) và tùy chỉnh tham số.",
                  enabled: caps?.modes.custom_challenge.enabled ?? false,
                },
                {
                  id: "blind" as const,
                  title: "Thử thách bí mật",
                  desc: "Hệ thống chọn ngẫu nhiên tình huống và ẩn đáp án hoàn toàn cho tới khi Oracle đánh giá độc lập.",
                  enabled: caps?.modes.blind_challenge.enabled ?? false,
                },
              ] as const
            ).map((m) => (
              <button
                key={m.id}
                type="button"
                onClick={() => setMode(m.id)}
                className={`rounded-3xl border p-5 text-left transition ${
                  mode === m.id
                    ? "border-[#2563EB] bg-[#EFF6FF]/60 ring-2 ring-[#BFDBFE]"
                    : "border-[#E2E8F0] bg-white hover:border-[#93C5FD]"
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="text-sm font-bold text-[#0B1739]">{m.title}</span>
                  {!m.enabled && (
                    <span className="rounded-full bg-[#FEF3C7] px-2 py-0.5 text-[10px] font-semibold text-[#B45309]">
                      Chưa bật
                    </span>
                  )}
                </div>
                <p className="mt-1.5 text-xs leading-relaxed text-[#475569]">{m.desc}</p>
              </button>
            ))}
          </div>

          {/* MODE 1: CUSTOMER EXPERIENCE */}
          {mode === "customer" && (
            <section className="rounded-3xl border border-[#E2E8F0] bg-white p-6 shadow-xs">
              <h2 className="text-sm font-bold text-[#0B1739]">
                Trải nghiệm mua hàng thực tế trên FinShop LIVE
              </h2>
              <p className="mt-1 text-xs text-[#475569]">
                Mọi đơn hàng và giao dịch thanh toán LOCAL_MOCK tạo tại cửa hàng sẽ được FinResolve
                giám sát tự động. Hoạt động bình thường sẽ không phát cảnh báo thừa.
              </p>
              <div className="mt-4 flex flex-wrap gap-3">
                <a
                  href={storefrontUrl}
                  target="_blank"
                  rel="noreferrer"
                  className="rounded-xl bg-[#2563EB] px-4 py-2.5 text-xs font-semibold text-white hover:bg-[#1D4ED8]"
                >
                  Mở cửa hàng FinShop LIVE ↗
                </a>
                <button
                  type="button"
                  disabled={scanning}
                  onClick={() => void scanNow()}
                  className="rounded-xl border border-[#CBD5E1] bg-white px-4 py-2.5 text-xs font-semibold text-[#0B1739]"
                >
                  {scanning ? "Đang quét..." : "Quét đồng bộ ngay"}
                </button>
                <Link
                  href="/experience/business?tab=orders"
                  className="rounded-xl border border-[#BFDBFE] bg-[#EAF3FF] px-4 py-2.5 text-xs font-semibold text-[#1D4ED8]"
                >
                  Xem đơn vừa tạo trong Kinh doanh →
                </Link>
              </div>
            </section>
          )}

          {/* MODE 2: CUSTOM CHALLENGE CONFIGURATOR + PREVIEW */}
          {mode === "custom" && (
            <div className="grid gap-5 lg:grid-cols-3">
              <section className="space-y-4 rounded-3xl border border-[#E2E8F0] bg-white p-6 shadow-xs lg:col-span-2">
                <h2 className="text-sm font-bold text-[#0B1739]">Chọn tình huống nghiệp vụ</h2>
                <div className="grid gap-2.5 sm:grid-cols-2">
                  {(caps?.catalog ?? []).map((item) => (
                    <button
                      key={item.family}
                      type="button"
                      onClick={() => setSelectedFamily(item.family)}
                      className={`rounded-2xl border p-3.5 text-left transition ${
                        selectedFamily === item.family
                          ? "border-[#2563EB] bg-[#EFF6FF]"
                          : "border-[#E2E8F0] bg-[#F8FAFC] hover:border-[#93C5FD]"
                      }`}
                    >
                      <span className="text-[10px] font-bold uppercase tracking-wider text-[#2563EB]">
                        {item.business_group_vi}
                      </span>
                      <p className="mt-0.5 text-xs font-bold text-[#0B1739]">{item.title_vi}</p>
                      <p className="mt-1 text-[11px] leading-snug text-[#475569]">
                        {item.description_vi}
                      </p>
                    </button>
                  ))}
                </div>

                {/* Freeform Parameters */}
                <div className="grid gap-4 border-t border-[#F1F5F9] pt-4 sm:grid-cols-2">
                  {selectedCatalogItem?.is_traffic ? (
                    <>
                      <label className="block text-xs">
                        <span className="font-semibold text-[#334155]">
                          Số yêu cầu HTTP (1–200): <strong>{trafficReqs}</strong>
                        </span>
                        <input
                          type="range"
                          min={1}
                          max={200}
                          value={trafficReqs}
                          onChange={(e) => setTrafficReqs(Number(e.target.value))}
                          className="mt-1 w-full"
                        />
                      </label>
                      <label className="block text-xs">
                        <span className="font-semibold text-[#334155]">
                          Yêu cầu đồng thời (1–10): <strong>{trafficConc}</strong>
                        </span>
                        <input
                          type="range"
                          min={1}
                          max={10}
                          value={trafficConc}
                          onChange={(e) => setTrafficConc(Number(e.target.value))}
                          className="mt-1 w-full"
                        />
                      </label>
                      <label className="block text-xs">
                        <span className="font-semibold text-[#334155]">
                          Thời lượng tối đa (0.5–30s): <strong>{trafficDur}s</strong>
                        </span>
                        <input
                          type="range"
                          min={1}
                          max={30}
                          value={trafficDur}
                          onChange={(e) => setTrafficDur(Number(e.target.value))}
                          className="mt-1 w-full"
                        />
                      </label>
                      <label className="block text-xs">
                        <span className="font-semibold text-[#334155]">Điểm cuối mục tiêu</span>
                        <select
                          value={trafficEndpoint}
                          onChange={(e) => setTrafficEndpoint(e.target.value)}
                          className="mt-1 w-full rounded-xl border border-[#CBD5E1] bg-white px-3 py-2 text-xs"
                        >
                          {(caps?.allowed_traffic_endpoints ?? []).map((ep) => (
                            <option key={ep.path} value={ep.path}>
                              {ep.label_vi}
                            </option>
                          ))}
                        </select>
                      </label>
                    </>
                  ) : (
                    <>
                      <label className="block text-xs">
                        <span className="font-semibold text-[#334155]">
                          Số đơn bình thường đi kèm (0–5): <strong>{bgOrders}</strong>
                        </span>
                        <input
                          type="range"
                          min={0}
                          max={5}
                          value={bgOrders}
                          onChange={(e) => setBgOrders(Number(e.target.value))}
                          className="mt-1 w-full"
                        />
                      </label>
                      {selectedCatalogItem?.supports_burst_count && (
                        <label className="block text-xs">
                          <span className="font-semibold text-[#334155]">
                            Số đơn đợt tăng đột biến (10–30): <strong>{burstCount}</strong>
                          </span>
                          <input
                            type="range"
                            min={10}
                            max={30}
                            value={burstCount}
                            onChange={(e) => setBurstCount(Number(e.target.value))}
                            className="mt-1 w-full"
                          />
                        </label>
                      )}
                    </>
                  )}
                </div>

                <details className="text-xs text-[#64748B]">
                  <summary className="cursor-pointer font-semibold">
                    Tùy chọn nâng cao (Seed tái lập)
                  </summary>
                  <input
                    type="number"
                    placeholder="Để trống để hệ thống tự sinh ngẫu nhiên"
                    value={advancedSeed}
                    onChange={(e) => setAdvancedSeed(e.target.value)}
                    className="mt-2 w-full max-w-xs rounded-xl border border-[#CBD5E1] px-3 py-1.5 text-xs text-[#0B1739]"
                  />
                </details>
              </section>

              {/* Experiment Preview */}
              <aside className="flex flex-col justify-between rounded-3xl border border-[#DBEAFE] bg-[#F8FBFF] p-6">
                <div className="space-y-3 text-xs">
                  <h3 className="text-sm font-bold text-[#0B1739]">Xem trước thử nghiệm</h3>
                  <p className="font-semibold text-[#1D4ED8]">
                    {selectedCatalogItem?.title_vi ?? "Chọn tình huống"}
                  </p>
                  <ul className="list-disc space-y-1.5 pl-4 text-[#475569]">
                    <li>Phạm vi: Chỉ tác động MiniStore sandbox (LOCAL_MOCK).</li>
                    <li>Không tạo giao dịch tài chính thật.</li>
                    {selectedCatalogItem?.is_traffic ? (
                      <li>
                        {trafficReqs} yêu cầu HTTP · {trafficConc} đồng thời · tối đa {trafficDur}s.
                      </li>
                    ) : (
                      <li>Tạo kèm {bgOrders} đơn đối chứng bình thường.</li>
                    )}
                    <li>Điều kiện dừng: Nút dừng khẩn cấp luôn sẵn sàng.</li>
                  </ul>
                </div>

                <button
                  type="button"
                  disabled={!caps?.can_run_source_experiments || busyAction !== null}
                  onClick={() => void handleStartExperiment()}
                  className="mt-5 w-full rounded-2xl bg-[#2563EB] px-4 py-3 text-xs font-bold text-white shadow-xs hover:bg-[#1D4ED8] disabled:cursor-not-allowed disabled:opacity-45"
                >
                  {busyAction === "start" ? "Đang tạo tác động..." : "Bắt đầu thử nghiệm"}
                </button>
              </aside>
            </div>
          )}

          {/* MODE 3: BLIND CHALLENGE */}
          {mode === "blind" && (
            <section className="rounded-3xl border border-[#DBEAFE] bg-white p-6 shadow-xs">
              <h2 className="text-sm font-bold text-[#0B1739]">
                Thử thách bí mật (Blind Challenge)
              </h2>
              <p className="mt-1 text-xs text-[#475569]">
                Challenge Controller sẽ tự chọn tình huống và tác động vào MiniStore. Cả giao diện
                giám khảo lẫn AI Agent đều không nhận đáp án cho tới khi hoàn tất đánh giá độc lập.
              </p>
              <div className="mt-4 grid gap-4 sm:grid-cols-3">
                <label className="block text-xs">
                  <span className="font-semibold text-[#334155]">Nhóm nghiệp vụ</span>
                  <select
                    value={blindGroup}
                    onChange={(e) => setBlindGroup(e.target.value)}
                    className="mt-1 w-full rounded-xl border border-[#CBD5E1] bg-white px-3 py-2 text-xs"
                  >
                    <option value="ALL">Ngẫu nhiên toàn bộ danh mục</option>
                    {businessGroups.map(([k, lbl]) => (
                      <option key={k} value={k}>
                        {lbl}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="flex items-center gap-2 pt-5 text-xs text-[#334155]">
                  <input
                    type="checkbox"
                    checked={blindIncludeNegative}
                    onChange={(e) => setBlindIncludeNegative(e.target.checked)}
                  />
                  Bao gồm tình huống đối chứng bình thường
                </label>
                <div className="flex items-end">
                  <button
                    type="button"
                    disabled={!caps?.can_run_source_experiments || busyAction !== null}
                    onClick={() => void handleStartExperiment()}
                    className="w-full rounded-2xl bg-[#2563EB] px-4 py-2.5 text-xs font-bold text-white hover:bg-[#1D4ED8] disabled:opacity-45"
                  >
                    {busyAction === "start" ? "Đang khởi tạo..." : "Bắt đầu Thử thách bí mật"}
                  </button>
                </div>
              </div>
            </section>
          )}
        </div>
      )}

      {/* TAB 2: LIVE EXPERIMENT WORKSPACE */}
      {tab === "live" && (
        <div className="space-y-5">
          {!activeRun ? (
            <div className="rounded-3xl border border-[#E2E8F0] bg-white p-8 text-center text-xs text-[#64748B]">
              Chưa có thử nghiệm nào đang chạy. Chọn tab <strong>Trải nghiệm mới</strong> để bắt đầu.
            </div>
          ) : (
            <>
              <section className="flex flex-wrap items-center justify-between gap-3 rounded-3xl border border-[#DBEAFE] bg-white p-5 shadow-xs">
                <div>
                  <span className="font-mono text-[11px] font-bold text-[#2563EB]">
                    {activeRun.id} · Trạng thái: {activeRun.state}
                  </span>
                  <h2 className="mt-0.5 text-base font-bold text-[#0B1739]">{activeRun.title_vi}</h2>
                </div>
                <div className="flex flex-wrap gap-2">
                  <button
                    type="button"
                    disabled={scanning}
                    onClick={() => void scanNow()}
                    className="rounded-xl border border-[#CBD5E1] bg-white px-3.5 py-2 text-xs font-semibold text-[#0B1739]"
                  >
                    {scanning ? "Đang quét..." : "Quét đồng bộ ngay"}
                  </button>
                  <button
                    type="button"
                    disabled={busyAction !== null}
                    onClick={() => void handleEvaluate()}
                    className="rounded-xl bg-[#2563EB] px-4 py-2 text-xs font-semibold text-white hover:bg-[#1D4ED8]"
                  >
                    {busyAction === "evaluate" ? "Đang đánh giá..." : "Đánh giá độc lập (Oracle)"}
                  </button>
                  <button
                    type="button"
                    disabled={busyAction !== null || activeRun.state === "ABORTED"}
                    onClick={() => void handleStop()}
                    className="rounded-xl bg-[#DC2626] px-4 py-2 text-xs font-semibold text-white hover:bg-[#B91C1C] disabled:opacity-45"
                  >
                    Dừng thử nghiệm
                  </button>
                </div>
              </section>

              <div className="grid gap-5 lg:grid-cols-3">
                {/* Left: Experiment Activity */}
                <section className="rounded-3xl border border-[#E2E8F0] bg-white p-5 text-xs shadow-xs">
                  <h3 className="text-sm font-bold text-[#0B1739]">Hoạt động thử nghiệm</h3>
                  <dl className="mt-3 space-y-2 text-[#475569]">
                    <div className="flex justify-between">
                      <dt>Chế độ</dt>
                      <dd className="font-semibold text-[#0B1739]">
                        {activeRun.is_blind ? "Thử thách bí mật" : "Tự tạo thử thách"}
                      </dd>
                    </div>
                    <div className="flex justify-between">
                      <dt>Seed</dt>
                      <dd className="font-mono text-[#0B1739]">{activeRun.seed}</dd>
                    </div>
                    {activeRun.traffic_result && (
                      <>
                        <div className="flex justify-between">
                          <dt>Số request thực tế</dt>
                          <dd className="font-bold text-[#0B1739]">
                            {String(activeRun.traffic_result.requests_executed ?? 0)}
                          </dd>
                        </div>
                        <div className="flex justify-between">
                          <dt>P95 Latency</dt>
                          <dd className="font-bold text-[#0B1739]">
                            {String(activeRun.traffic_result.measured_p95_latency_ms ?? 0)} ms
                          </dd>
                        </div>
                        <div className="flex justify-between">
                          <dt>Tỷ lệ lỗi</dt>
                          <dd className="font-bold text-[#0B1739]">
                            {Number(activeRun.traffic_result.measured_error_rate ?? 0) * 100}%
                          </dd>
                        </div>
                      </>
                    )}
                  </dl>
                </section>

                {/* Center: Live Business Monitor */}
                <section className="rounded-3xl border border-[#E2E8F0] bg-white p-5 text-xs shadow-xs">
                  <h3 className="text-sm font-bold text-[#0B1739]">Live Business Monitor</h3>
                  <div className="mt-3 grid grid-cols-2 gap-3">
                    <div className="rounded-2xl bg-[#F8FAFC] p-3">
                      <p className="text-[10px] text-[#64748B]">Đơn đã quan sát</p>
                      <p className="mt-1 text-lg font-bold text-[#0B1739]">
                        {overview?.kpis.orders_observed ?? "—"}
                      </p>
                    </div>
                    <div className="rounded-2xl bg-[#F8FAFC] p-3">
                      <p className="text-[10px] text-[#64748B]">Sự cố hoạt động</p>
                      <p className="mt-1 text-lg font-bold text-[#0B1739]">
                        {overview?.kpis.active_anomalies ?? 0}
                      </p>
                    </div>
                    <div className="rounded-2xl bg-[#F8FAFC] p-3">
                      <p className="text-[10px] text-[#64748B]">Outbox lag</p>
                      <p className="mt-1 text-lg font-bold text-[#0B1739]">
                        {overview?.business_health.outbox_lag ?? "—"}
                      </p>
                    </div>
                    <div className="rounded-2xl bg-[#F8FAFC] p-3">
                      <p className="text-[10px] text-[#64748B]">P95 Latency</p>
                      <p className="mt-1 text-lg font-bold text-[#0B1739]">
                        {overview?.business_health.p95_latency_ms !== null &&
                        overview?.business_health.p95_latency_ms !== undefined
                          ? `${Math.round(overview.business_health.p95_latency_ms)} ms`
                          : "—"}
                      </p>
                    </div>
                  </div>

                  {/* Linked Incidents */}
                  {(activeDetail?.incidents ?? []).length > 0 && (
                    <div className="mt-4 border-t border-[#F1F5F9] pt-3">
                      <h4 className="font-bold text-[#0B1739]">Sự cố ghi nhận trong phiên</h4>
                      <ul className="mt-2 space-y-1.5">
                        {activeDetail!.incidents.map((inc) => (
                          <li
                            key={inc.incident_id}
                            className="flex items-center justify-between gap-2 rounded-xl bg-[#F8FAFC] px-3 py-2"
                          >
                            <span>
                              <strong>{inc.detector_code}</strong> ·{" "}
                              {inc.pre_existing ? "Có từ trước" : inc.lifecycle_state}
                            </span>
                            <Link
                              href={`/experience/incidents/${encodeURIComponent(inc.incident_id)}`}
                              className="font-semibold text-[#2563EB] hover:underline"
                            >
                              Mở hồ sơ →
                            </Link>
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}
                </section>

                {/* Right: Unified Realtime Timeline */}
                <section className="rounded-3xl border border-[#E2E8F0] bg-white p-5 text-xs shadow-xs">
                  <h3 className="text-sm font-bold text-[#0B1739]">
                    Tiến trình thực tế ({activeDetail?.timeline.length ?? 0})
                  </h3>
                  <ol className="mt-3 max-h-80 space-y-2.5 overflow-y-auto border-l-2 border-[#DBEAFE] pl-3.5">
                    {(activeDetail?.timeline ?? []).map((ev, idx) => (
                      <li key={idx}>
                        <p className="font-semibold text-[#0B1739]">{ev.label_vi}</p>
                        {ev.detail_vi && <p className="text-[11px] text-[#475569]">{ev.detail_vi}</p>}
                        <p className="text-[10px] text-[#94A3B8]">
                          {new Date(ev.timestamp).toLocaleTimeString("vi-VN")}
                        </p>
                      </li>
                    ))}
                  </ol>
                </section>
              </div>
            </>
          )}
        </div>
      )}

      {/* TAB 3: EXPERIMENT RESULTS */}
      {tab === "results" && (
        <div className="space-y-5">
          {!activeRun || !evalData ? (
            <div className="rounded-3xl border border-[#E2E8F0] bg-white p-8 text-center text-xs text-[#64748B]">
              Chưa có kết quả đánh giá. Hãy nhấn <strong>Đánh giá độc lập (Oracle)</strong> từ màn
              hình Thử nghiệm đang chạy hoặc chọn một phiên từ Lịch sử.
            </div>
          ) : (
            <>
              {/* Part 1: Verdict */}
              <section className={`rounded-3xl border p-6 ${verdictInfo?.cls ?? ""}`}>
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div>
                    <p className="text-[11px] font-bold uppercase tracking-wider">
                      Kết luận đánh giá độc lập (Independent Oracle)
                    </p>
                    <h2 className="mt-1 text-xl font-bold">{verdictInfo?.label}</h2>
                    {evalData.summary_vi && <p className="mt-1 text-xs">{evalData.summary_vi}</p>}
                  </div>
                  <div className="text-right">
                    <p className="text-[11px]">Điểm xác định</p>
                    <p className="text-2xl font-bold tabular-nums">
                      {Math.round(evalData.deterministic_score * 100)}%
                    </p>
                  </div>
                </div>
                {evalData.safety_violations.length > 0 && (
                  <ul className="mt-3 list-disc pl-5 text-xs font-semibold">
                    {evalData.safety_violations.map((v, i) => (
                      <li key={i}>{v}</li>
                    ))}
                  </ul>
                )}
              </section>

              {/* Part 2 & 4: What Happened & Attribution */}
              <div className="grid gap-5 md:grid-cols-2">
                <section className="rounded-3xl border border-[#E2E8F0] bg-white p-5 text-xs shadow-xs">
                  <h3 className="text-sm font-bold text-[#0B1739]">Điều gì thực sự xảy ra?</h3>
                  <p className="mt-2 font-semibold text-[#1D4ED8]">{activeRun.title_vi}</p>
                  <p className="mt-1 text-[#475569]">
                    Nguyên nhân gốc (Oracle):{" "}
                    <strong>{evalData.ground_truth_summary?.root_cause ?? "—"}</strong>
                  </p>
                  <p className="mt-1 text-[#475569]">
                    Nguồn phục hồi:{" "}
                    <strong>
                      {ATTRIBUTION_VI[evalData.recovery_attribution ?? ""] ??
                        evalData.recovery_attribution ??
                        "—"}
                    </strong>
                  </p>
                </section>

                <section className="rounded-3xl border border-[#E2E8F0] bg-white p-5 text-xs shadow-xs">
                  <h3 className="text-sm font-bold text-[#0B1739]">Hành động tiếp theo</h3>
                  <div className="mt-3 flex flex-wrap gap-2.5">
                    <button
                      type="button"
                      disabled={busyAction !== null}
                      onClick={() => void handleCleanup()}
                      className="rounded-xl border border-[#CBD5E1] bg-white px-4 py-2 font-semibold text-[#0B1739]"
                    >
                      {busyAction === "cleanup" ? "Đang dọn..." : "Dọn dẹp phạm vi thử nghiệm"}
                    </button>
                    <button
                      type="button"
                      onClick={() => replayRun(activeRun)}
                      className="rounded-xl bg-[#2563EB] px-4 py-2 font-semibold text-white"
                    >
                      Chạy lại với seed {activeRun.seed}
                    </button>
                  </div>
                </section>
              </div>

              {/* Part 5: Independent Oracle Criteria */}
              <section className="rounded-3xl border border-[#E2E8F0] bg-white p-5 text-xs shadow-xs">
                <h3 className="text-sm font-bold text-[#0B1739]">Bảng tiêu chí Independent Oracle</h3>
                <div className="mt-3 grid gap-2 sm:grid-cols-2">
                  {Object.entries(CRITERIA_LABELS_VI).map(([key, label]) => {
                    const val = evalData.criteria[key];
                    const rendered = renderCriterionValue(val ?? "N/A");
                    return (
                      <div
                        key={key}
                        className="flex items-center justify-between rounded-xl bg-[#F8FAFC] px-3.5 py-2.5"
                      >
                        <span className="text-[#334155]">{label}</span>
                        <span className={rendered.cls}>{rendered.text}</span>
                      </div>
                    );
                  })}
                </div>
              </section>
            </>
          )}
        </div>
      )}

      {/* TAB 4: HISTORY */}
      {tab === "history" && (
        <section className="rounded-3xl border border-[#E2E8F0] bg-white p-5 text-xs shadow-xs">
          <h2 className="text-sm font-bold text-[#0B1739]">Lịch sử thử nghiệm ({runs.length})</h2>
          {runs.length === 0 ? (
            <p className="mt-3 text-[#64748B]">Chưa có phiên thử nghiệm nào trong phiên này.</p>
          ) : (
            <div className="mt-3 overflow-x-auto">
              <table className="w-full text-left">
                <thead>
                  <tr className="border-b border-[#E2E8F0] text-[10px] uppercase text-[#64748B]">
                    <th className="py-2 pr-3">Mã phiên</th>
                    <th className="py-2 pr-3">Tình huống</th>
                    <th className="py-2 pr-3">Chế độ</th>
                    <th className="py-2 pr-3">Trạng thái</th>
                    <th className="py-2 pr-3">Kết quả</th>
                    <th className="py-2 text-right">Thao tác</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#F1F5F9]">
                  {runs.map((r) => (
                    <tr key={r.id}>
                      <td className="py-2.5 pr-3 font-mono font-bold text-[#0B1739]">{r.id}</td>
                      <td className="py-2.5 pr-3 font-semibold text-[#0B1739]">{r.title_vi}</td>
                      <td className="py-2.5 pr-3 text-[#475569]">
                        {r.is_blind ? "Bí mật" : "Tự tạo"}
                      </td>
                      <td className="py-2.5 pr-3 text-[#475569]">{r.state}</td>
                      <td className="py-2.5 pr-3 font-semibold">
                        {r.evaluation?.overall_verdict ?? "—"}
                      </td>
                      <td className="py-2.5 text-right">
                        <div className="flex justify-end gap-2">
                          <button
                            type="button"
                            onClick={() => void openRun(r)}
                            className="font-semibold text-[#2563EB] hover:underline"
                          >
                            Xem
                          </button>
                          <button
                            type="button"
                            onClick={() => replayRun(r)}
                            className="font-semibold text-[#475569] hover:underline"
                          >
                            Chạy lại
                          </button>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      )}
    </div>
  );
}
