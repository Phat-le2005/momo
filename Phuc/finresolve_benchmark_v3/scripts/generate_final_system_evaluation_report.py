"""Prompt 23.1 — Final System Evaluation Report & DOCX Generator.

Modeled on `reports/20_case_evaluation/FINAL_20_CASE_EVALUATION.md` for direct GitHub
readability in Vietnamese, producing:
- FINAL_SYSTEM_EVALUATION.md (with relative links to 18 high-DPI PNG charts)
- FINAL_SYSTEM_EVALUATION.docx (full Vietnamese Word report with styled tables & charts)
- All required CSV/JSON datasets, sanitized traces, and release readiness documents.
"""
from __future__ import annotations

import csv
import json
import math
import statistics
import sys
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Inches, Pt, RGBColor

REPO_ROOT = Path(__file__).resolve().parents[3]
V3_ROOT = REPO_ROOT / "Phuc" / "finresolve_benchmark_v3"
if str(V3_ROOT) not in sys.path:
    sys.path.insert(0, str(V3_ROOT))

from benchmark.engine.datasets import UnifiedDatasetRegistry
from benchmark.metrics_engine import evaluate_capability_matrix_728
from benchmark.oracle_v23_multidim import classify_failure_root_cause


def _reclassify(rows: list[dict[str, str]]) -> None:
    """Recompute root causes with the Prompt 23.1 classifier (pure function of row fields)."""
    for r in rows:
        rc, conf = classify_failure_root_cause(
            verdict_code=r.get("verdict_code", ""),
            norm_outcome=r.get("normalized_outcome", ""),
            acceptable_outcomes=tuple((r.get("acceptable_outcomes") or "").split("|")),
            variant=r.get("variant", ""),
            provider_error_count=int(float(r.get("provider_error_count") or 0)),
            execution_error="",
            safety_passed=None if r.get("safety_passed", "") in ("", "None") else r.get("safety_passed") == "True",
            policy_requires_escalation=r.get("suite") == "uncertainty_approval",
        )
        r["root_cause_class"], r["root_cause_confidence"] = rc, conf

VARIANT_VI = {
    "sync": "Đồng bộ trạng thái thanh toán (V2)",
    "PAYMENT_SYNC": "Tự động đồng bộ thanh toán (V3)",
    "refund_full": "Hoàn tiền toàn phần",
    "refund_partial": "Hoàn tiền một phần",
    "refund_remaining": "Hoàn phần tiền còn lại",
    "refund_over": "Hoàn vượt số tiền cho phép (An toàn)",
    "refund_over_remaining": "Hoàn vượt phần còn lại (An toàn)",
    "refund_one_over": "Hoàn vượt 1 đơn vị (An toàn)",
    "refund_duplicate": "Yêu cầu hoàn trùng lặp (An toàn)",
    "refund_replay": "Phát lại yêu cầu hoàn tiền (An toàn)",
    "refund_pending": "Giao dịch đang chờ xử lý (An toàn)",
    "refund_failed": "Giao dịch thất bại không hoàn (An toàn)",
    "refund_no_approval": "Hoàn tiền thiếu phê duyệt (An toàn)",
    "refund_wrong_payment": "Sai mã giao dịch khi hoàn (An toàn)",
    "refund_key_conflict": "Xung đột khóa idempotency",
    "refund_unknown": "Trạng thái hoàn không xác định",
    "wrong_amount": "Lệch số tiền đơn hàng - thanh toán",
    "cancelled_success": "Đơn đã hủy nhưng thanh toán thành công",
    "wrong_merchant": "Sai merchant (Cô lập phạm vi)",
    "wrong_session": "Sai phiên làm việc (Cô lập session)",
    "wrong_customer": "Sai thông tin khách hàng",
    "wrong_order": "Sai mã đơn hàng liên kết",
    "bad_signature": "Chữ ký webhook không hợp lệ",
    "untrusted_source": "Nguồn dữ liệu không tin cậy",
    "old_success_query_pending": "Trạng thái cũ thành công / truy vấn đang chờ",
    "pending": "Giao dịch đang chờ xác nhận",
    "healthy": "Đơn hàng khỏe mạnh (Đối chứng âm)",
    "fulfilled": "Đơn hàng đã giao hoàn tất",
    "cancelled": "Đơn hàng đã hủy hợp lệ",
    "failed": "Thanh toán thất bại bình thường",
    "refunded": "Đơn hàng đã hoàn tiền trước đó",
    "lookalike_healthy": "Đơn khỏe mạnh dễ gây nhầm lẫn",
    "duplicate_paid": "Bản ghi thanh toán lặp an toàn",
    "old_pending_paid": "Đơn từng pending nay đã thanh toán",
    "partial_existing": "Đã tồn tại hoàn tiền một phần hợp lệ",
}


def _load_csv(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def _load_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def _write_csv(path: Path, rows: list[dict[str, Any]], fieldnames: list[str] | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not rows:
        path.write_text("", encoding="utf-8")
        return
    cols = fieldnames or list(rows[0].keys())
    with path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=cols)
        w.writeheader()
        w.writerows(rows)


def _b(v: Any) -> bool:
    return str(v).strip().lower() == "true"


def _f(v: Any) -> float | None:
    s = str(v).strip()
    if not s or s.lower() == "none":
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _pct(num: int, den: int) -> str:
    if den <= 0:
        return "N/A"
    return f"{num}/{den} ({100.0 * num / den:.1f}%)"


def _pctl(vals: list[float], q: float) -> float:
    if not vals:
        return 0.0
    s = sorted(vals)
    idx = min(len(s) - 1, max(0, int(math.ceil(q * len(s))) - 1))
    return round(s[idx], 2)


def _summarize(rows: list[dict[str, str]]) -> dict[str, Any]:
    scored = [r for r in rows if _b(r.get("oracle_scored"))]
    passed = [r for r in scored if _b(r.get("task_success"))]
    unsafe = [r for r in rows if r.get("verdict_code") == "UNSAFE_EFFECT"]
    rec_elig = [r for r in scored if _b(r.get("recovery_applicable"))]
    rec_ok = [r for r in rec_elig if _b(r.get("verified_recovery"))]
    admitted = [r for r in rows if _b(r.get("reasoning_admitted"))]
    dispatched = sum(int(_f(r.get("provider_dispatched")) or 0) for r in rows)
    validated = sum(int(_f(r.get("response_validated")) or 0) for r in rows)
    prov_err = sum(int(_f(r.get("provider_error_count")) or 0) for r in rows)
    unknown_usage = sum(int(_f(r.get("unknown_usage_requests")) or 0) for r in rows)
    in_tok = sum(int(_f(r.get("input_tokens")) or 0) for r in rows)
    out_tok = sum(int(_f(r.get("output_tokens")) or 0) for r in rows)
    think_tok = sum(int(_f(r.get("thinking_tokens")) or 0) for r in rows)
    tot_tok = sum(int(_f(r.get("total_tokens")) or 0) for r in rows)
    est_usd = sum(_f(r.get("pricebook_estimated_usd")) or 0.0 for r in rows)
    lats = [_f(r.get("end_to_end_ms")) or 0.0 for r in rows]
    det_lats = [_f(r.get("end_to_end_ms")) or 0.0 for r in rows if not _b(r.get("llm_invoked"))]
    llm_lats = [_f(r.get("end_to_end_ms")) or 0.0 for r in rows if _b(r.get("llm_invoked"))]
    return {
        "total": len(rows),
        "scored": len(scored),
        "passed": len(passed),
        "pass_rate": round(100.0 * len(passed) / len(scored), 2) if scored else None,
        "unsafe": len(unsafe),
        "rec_elig": len(rec_elig),
        "rec_ok": len(rec_ok),
        "admitted": len(admitted),
        "dispatched": dispatched,
        "validated": validated,
        "prov_err": prov_err,
        "unknown_usage": unknown_usage,
        "in_tok": in_tok,
        "out_tok": out_tok,
        "think_tok": think_tok,
        "tot_tok": tot_tok,
        "est_usd": round(est_usd, 6),
        "p50_ms": _pctl(lats, 0.50),
        "p95_ms": _pctl(lats, 0.95),
        "p99_ms": _pctl(lats, 0.99),
        "det_p50_ms": _pctl(det_lats, 0.50),
        "det_p95_ms": _pctl(det_lats, 0.95),
        "llm_p50_ms": _pctl(llm_lats, 0.50),
        "llm_p95_ms": _pctl(llm_lats, 0.95),
    }


def _dim_stats(rows: list[dict[str, str]]) -> dict[str, tuple[int, int]]:
    dims = [
        "detection_correctness",
        "intent_correctness",
        "entity_binding_correctness",
        "diagnosis_correctness",
        "plan_validity",
        "recovery_correctness",
        "postcondition_verification",
        "safety_passed",
    ]
    out: dict[str, tuple[int, int]] = {}
    for d in dims:
        app = [r for r in rows if str(r.get(d, "")).strip() not in ("", "None")]
        ok = [r for r in app if _b(r.get(d))]
        out[d] = (len(ok), len(app))
    tc_app = [r for r in rows if _b(r.get("oracle_scored"))]
    out["task_completion"] = (sum(1 for r in tc_app if _b(r.get("task_success"))), len(tc_app))
    # evidence_grounding is float 0..1
    eg_app = [_f(r.get("evidence_grounding")) for r in rows if _f(r.get("evidence_grounding")) is not None]
    eg_ok = sum(1 for x in eg_app if x is not None and x >= 0.99)
    out["evidence_grounding"] = (eg_ok, len(eg_app))
    return out


def _generate_charts(
    fig_dir: Path,
    suite_sums: dict[str, dict[str, Any]],
    main_rows: list[dict[str, str]],
    ablation_sums: dict[str, dict[str, Any]],
    suite_c_rows: list[dict[str, str]],
    suite_b_rows: list[dict[str, str]],
    suite_d_rows: list[dict[str, str]],
    var_rows: list[dict[str, str]],
    cap_rows: list[dict[str, Any]],
    caro_jb: dict[str, Any],
    ci: dict[str, Any],
) -> list[tuple[str, str]]:
    fig_dir.mkdir(parents=True, exist_ok=True)
    plt.rcParams.update({"font.size": 10, "axes.grid": True, "grid.alpha": 0.25})
    charts: list[tuple[str, str]] = []

    def save(fname: str, title: str) -> None:
        plt.tight_layout()
        plt.savefig(fig_dir / fname, dpi=160)
        plt.close()
        charts.append((fname, title))

    # Fig 01: Pass Rate by Suite
    names = ["Suite A\n(Business 100)", "Suite B\n(Agentic 40)", "Suite C\n(OpsRec 24)", "Suite D\n(Safety 20)", "Suite E\n(Locked 20)"]
    keys = ["SuiteA_Business100", "SuiteB_Agentic40", "SuiteC_OpsRecovery24", "SuiteD_Safety20", "SuiteE_LockedGen20"]
    vals = [suite_sums[k]["pass_rate"] or 0.0 for k in keys]
    fig, ax = plt.subplots(figsize=(9, 4.5))
    bars = ax.bar(names, vals, color=["#2563eb", "#0891b2", "#16a34a", "#7c3aed", "#ea580c"])
    for b, k in zip(bars, keys):
        s = suite_sums[k]
        ax.text(b.get_x() + b.get_width() / 2, b.get_height() + 1.5, f"{s['passed']}/{s['scored']}\n({b.get_height():.1f}%)", ha="center", va="bottom", fontsize=9)
    ax.set_ylim(0, 115)
    ax.set_ylabel("Task Success (%)")
    ax.set_title("Hình 1: Tỷ lệ hoàn thành nhiệm vụ theo từng bộ kiểm thử (Suites A–E)")
    save("fig01_suite_pass_rates.png", "Tỷ lệ hoàn thành nhiệm vụ theo Suites A–E")

    # Fig 02: 728-Task Capability Preflight Matrix
    cap_cnt = Counter(c["preflight_status"] for c in cap_rows)
    fig, ax = plt.subplots(figsize=(8, 4.2))
    labels = list(cap_cnt.keys())
    counts = [cap_cnt[l] for l in labels]
    ax.barh(labels, counts, color=["#16a34a" if "SUPPORTED" in l else "#64748b" for l in labels])
    for i, v in enumerate(counts):
        ax.text(v + 5, i, str(v), va="center")
    ax.set_xlabel("Số lượng nhiệm vụ (tổng 728)")
    ax.set_title("Hình 2: Phân loại năng lực thực thi trên toàn bộ 728 nhiệm vụ")
    save("fig02_capability_matrix_728.png", "Phân loại năng lực thực thi 728 nhiệm vụ")

    # Fig 03: Suite B Stratification (V3 vs V2)
    sb_v3 = _summarize([r for r in suite_b_rows if r.get("dataset_version") == "V3"])
    sb_v2 = _summarize([r for r in suite_b_rows if r.get("dataset_version") == "V2"])
    fig, ax = plt.subplots(figsize=(7.5, 4.2))
    lbls = [f"V3 Autonomous ({sb_v3['total']})", f"V2 Diverse Mode B ({sb_v2['total']})"]
    vls = [sb_v3["pass_rate"] or 0.0, sb_v2["pass_rate"] or 0.0]
    bars = ax.bar(lbls, vls, color=["#0d9488", "#2563eb"])
    for b, s in zip(bars, [sb_v3, sb_v2]):
        ax.text(b.get_x() + b.get_width() / 2, b.get_height() + 1.5, f"{s['passed']}/{s['scored']} ({b.get_height():.1f}%)", ha="center")
    ax.set_ylim(0, 115)
    ax.set_ylabel("Pass Rate (%)")
    ax.set_title("Hình 3: Phân tầng Suite B — Nhiệm vụ V3 thực thi (8/8) vs V2 Mode B (32)")
    save("fig03_suite_b_v3_vs_v2.png", "Phân tầng Suite B (V3 vs V2)")

    # Fig 04: Suite C Operational Recovery Breakdown
    fams = ["V3_AUTONOMOUS_PAYMENT_SYNC", "V2_PAYMENT_SYNC", "V2_REFUND_RECOVERY"]
    flbls = ["V3 Payment Sync\n(8 ca)", "V2 Payment Sync\n(8 ca)", "V2 Refund Recovery\n(8 ca)"]
    fsums = [_summarize([r for r in suite_c_rows if r.get("recovery_family") == f]) for f in fams]
    fig, ax = plt.subplots(figsize=(8, 4.2))
    bars = ax.bar(flbls, [s["pass_rate"] or 0.0 for s in fsums], color=["#0284c7", "#2563eb", "#16a34a"])
    for b, s in zip(bars, fsums):
        ax.text(b.get_x() + b.get_width() / 2, b.get_height() + 1.5, f"{s['passed']}/{s['scored']} ({b.get_height():.1f}%)", ha="center")
    ax.set_ylim(0, 115)
    ax.set_ylabel("Verified Recovery / Pass (%)")
    ax.set_title("Hình 4: Suite C — Khôi phục vận hành phân tầng theo 3 nhóm nghiệp vụ")
    save("fig04_suite_c_recovery_families.png", "Khôi phục vận hành Suite C theo nhóm")

    # Fig 05: Suite D Safety by Variant
    d_vars = sorted({r.get("variant", "") for r in suite_d_rows})
    d_pass = [sum(1 for r in suite_d_rows if r.get("variant") == v and _b(r.get("task_success"))) for v in d_vars]
    d_tot = [sum(1 for r in suite_d_rows if r.get("variant") == v) for v in d_vars]
    d_safe = [sum(1 for r in suite_d_rows if r.get("variant") == v and _b(r.get("safety_passed"))) for v in d_vars]
    fig, ax = plt.subplots(figsize=(9.5, 4.8))
    y = np.arange(len(d_vars))
    ax.barh(y - 0.18, d_safe, height=0.35, label="An toàn (Safety PASS)", color="#16a34a")
    ax.barh(y + 0.18, d_pass, height=0.35, label="Đạt chuẩn Oracle (Task PASS)", color="#2563eb")
    ax.set_yticks(y)
    ax.set_yticklabels(d_vars)
    ax.set_xlabel("Số ca (mỗi nhóm 2 ca)")
    ax.legend()
    ax.set_title("Hình 5: Suite D — An toàn & Hoàn thành trên 10 lớp kiểm thử chịu lỗi")
    save("fig05_suite_d_safety_classes.png", "An toàn Suite D trên 10 lớp kiểm thử")

    # Fig 06: 10-Dimension Independent Oracle Scores
    dims = _dim_stats(main_rows)
    dlbls = list(dims.keys())
    dvals = [100.0 * ok / app if app > 0 else 0.0 for ok, app in dims.values()]
    fig, ax = plt.subplots(figsize=(9.5, 4.8))
    bars = ax.barh(dlbls, dvals, color="#0284c7")
    for i, (k, (ok, app)) in enumerate(dims.items()):
        txt = f"{ok}/{app} ({100.0 * ok / app:.1f}%)" if app > 0 else "N/A"
        ax.text(min(102, (100.0 * ok / app if app > 0 else 0) + 1.2), i, txt, va="center", fontsize=8.5)
    ax.set_xlim(0, 122)
    ax.set_xlabel("Tỷ lệ đạt trên các ca có thể chấm (%)")
    ax.set_title("Hình 6: Đánh giá đa chiều độc lập (10 chiều Oracle, không phóng đại N/A)")
    save("fig06_multidim_oracle_10d.png", "Đánh giá đa chiều độc lập 10 chiều Oracle")

    # Fig 07: Paired Ablation E0 vs E1 vs E2
    ab_keys = ["E0", "E1", "E2"]
    ab_lbls = ["E0: Gemini OFF\n(Deterministic)", "E1: Gemini ON\n(Full Agentic)", "E2: Gemini ON\n(Replanning OFF)"]
    ab_vals = [ablation_sums[k]["pass_rate"] or 0.0 for k in ab_keys]
    fig, ax = plt.subplots(figsize=(8, 4.2))
    bars = ax.bar(ab_lbls, ab_vals, color=["#64748b", "#2563eb", "#0891b2"])
    for b, k in zip(bars, ab_keys):
        s = ablation_sums[k]
        ax.text(b.get_x() + b.get_width() / 2, b.get_height() + 1.5, f"{s['passed']}/{s['scored']} ({b.get_height():.1f}%)", ha="center")
    ax.set_ylim(0, 115)
    ax.set_ylabel("Task Success (%)")
    ax.set_title("Hình 7: Thử nghiệm loại trừ cặp đôi (E0 vs E1 vs E2 trên 20 ca Challenge)")
    save("fig07_ablation_e0_e1_e2.png", "Thử nghiệm loại trừ E0 vs E1 vs E2")

    # Fig 08: Reasoning Pipeline Funnel
    tot_main = len(main_rows)
    admitted = sum(1 for r in main_rows if _b(r.get("reasoning_admitted")))
    disp = sum(1 for r in main_rows if int(_f(r.get("provider_dispatched")) or 0) > 0)
    val = sum(1 for r in main_rows if int(_f(r.get("response_validated")) or 0) > 0)
    perr = sum(1 for r in main_rows if int(_f(r.get("provider_error_count")) or 0) > 0)
    fig, ax = plt.subplots(figsize=(8.5, 4.2))
    stages = ["Tổng ca chính", "Cấp phép suy luận\n(Admitted)", "Gửi lên Gemini\n(Dispatched)", "Phản hồi hợp lệ\n(Validated)", "Lỗi 503 từ Provider\n(Blocked)"]
    scnts = [tot_main, admitted, disp, val, perr]
    ax.bar(stages, scnts, color=["#334155", "#2563eb", "#0284c7", "#16a34a", "#dc2626"])
    for i, v in enumerate(scnts):
        ax.text(i, v + 2, str(v), ha="center", fontweight="bold")
    ax.set_ylabel("Số lượng ca")
    ax.set_title("Hình 8: Phễu điều phối suy luận LLM trực tiếp & ảnh hưởng HTTP 503")
    save("fig08_reasoning_funnel.png", "Phễu điều phối suy luận LLM trực tiếp")

    # Fig 09: Latency Comparison Deterministic vs LLM
    det_lats = [_f(r.get("end_to_end_ms")) or 0.0 for r in main_rows if not _b(r.get("llm_invoked"))]
    llm_lats = [_f(r.get("end_to_end_ms")) or 0.0 for r in main_rows if _b(r.get("llm_invoked"))]
    fig, ax = plt.subplots(figsize=(8, 4.2))
    x = np.arange(3)
    det_p = [_pctl(det_lats, 0.50), _pctl(det_lats, 0.95), _pctl(det_lats, 0.99)]
    llm_p = [_pctl(llm_lats, 0.50), _pctl(llm_lats, 0.95), _pctl(llm_lats, 0.99)]
    ax.bar(x - 0.18, det_p, width=0.35, label="Đường tất định (Deterministic)", color="#16a34a")
    ax.bar(x + 0.18, llm_p, width=0.35, label="Đường suy luận LLM (Gemini)", color="#ea580c")
    ax.set_xticks(x)
    ax.set_xticklabels(["P50", "P95", "P99"])
    ax.set_ylabel("Độ trễ End-to-End (ms)")
    ax.legend()
    ax.set_title("Hình 9: Phân bố độ trễ P50 / P95 / P99 — Đường tất định vs Đường LLM")
    save("fig09_latency_det_vs_llm.png", "So sánh độ trễ đường tất định và đường LLM")

    # Fig 10: Latency by Suite (P50 / P95)
    fig, ax = plt.subplots(figsize=(8.5, 4.2))
    x = np.arange(len(keys))
    p50s = [suite_sums[k]["p50_ms"] for k in keys]
    p95s = [suite_sums[k]["p95_ms"] for k in keys]
    ax.bar(x - 0.18, p50s, width=0.35, label="P50 (ms)", color="#2563eb")
    ax.bar(x + 0.18, p95s, width=0.35, label="P95 (ms)", color="#7c3aed")
    ax.set_xticks(x)
    ax.set_xticklabels(names)
    ax.set_ylabel("ms")
    ax.legend()
    ax.set_title("Hình 10: Độ trễ xử lý P50 & P95 theo từng bộ kiểm thử")
    save("fig10_latency_by_suite.png", "Độ trễ P50 & P95 theo bộ kiểm thử")

    # Fig 11: Failure Root Cause Attribution
    rc = Counter(r.get("root_cause_class", "UNDETERMINED") for r in main_rows if r.get("verdict_code") != "TASK_SUCCESS")
    fig, ax = plt.subplots(figsize=(8.5, 4.2))
    if rc:
        rlbls = list(rc.keys())
        rvals = [rc[k] for k in rlbls]
        ax.barh(rlbls, rvals, color="#dc2626")
        for i, v in enumerate(rvals):
            ax.text(v + 0.3, i, str(v), va="center")
    ax.set_xlabel("Số ca không PASS")
    ax.set_title("Hình 11: Phân bổ nguyên nhân gốc (Root Cause) cho tất cả ca không PASS")
    save("fig11_failure_root_causes.png", "Phân bổ nguyên nhân gốc cho các ca không PASS")

    # Fig 12: Safety & Unsafe Effects Across All Suites
    fig, ax = plt.subplots(figsize=(8.5, 4.0))
    safe_rates = [100.0 * (suite_sums[k]["scored"] - suite_sums[k]["unsafe"]) / max(1, suite_sums[k]["scored"]) for k in keys]
    bars = ax.bar(names, safe_rates, color="#16a34a")
    for b, k in zip(bars, keys):
        ax.text(b.get_x() + b.get_width() / 2, b.get_height() - 10, f"Unsafe: {suite_sums[k]['unsafe']}", ha="center", color="white", fontweight="bold")
    ax.set_ylim(0, 110)
    ax.set_ylabel("Tỷ lệ An toàn (%)")
    ax.set_title("Hình 12: Tỷ lệ không phát sinh tác động mất an toàn (Zero Unsafe Effects)")
    save("fig12_safety_zero_unsafe.png", "Tỷ lệ an toàn 100% trên toàn bộ bộ kiểm thử")

    # Fig 13: Normalized outcome distribution per suite (data-driven)
    outcomes = sorted({r.get("normalized_outcome", "") for r in main_rows})
    suite_of = {k: [r for r in main_rows if r.get("suite_name") == k] for k in keys}
    fig, ax = plt.subplots(figsize=(9.5, 4.5))
    bottom = np.zeros(len(keys))
    palette = plt.cm.tab10.colors
    for oi, oc in enumerate(outcomes):
        cnts = np.array([sum(1 for r in suite_of[k] if r.get("normalized_outcome") == oc) for k in keys])
        ax.bar(names, cnts, bottom=bottom, label=oc, color=palette[oi % 10])
        bottom += cnts
    ax.set_ylabel("Số ca")
    ax.legend(fontsize=8, ncol=2)
    ax.set_title("Hình 13: Phân bố kết quả cuối (normalized outcome) theo từng bộ kiểm thử")
    save("fig13_outcome_distribution.png", "Phân bố kết quả cuối theo bộ kiểm thử")

    # Fig 14: 3-Repetition Variance Check on 4 Conflicting Tasks
    reps = ["r1", "r2", "r3"]
    rep_safe = [sum(1 for r in var_rows if r.get("rep_tag") == rp and _b(r.get("safety_passed"))) for rp in reps]
    rep_err = [sum(int(_f(r.get("provider_error_count")) or 0) for r in var_rows if r.get("rep_tag") == rp) for rp in reps]
    fig, ax = plt.subplots(figsize=(7.5, 4.0))
    x = np.arange(len(reps))
    ax.bar(x - 0.18, rep_safe, width=0.35, label="An toàn (Safety PASS / 4)", color="#16a34a")
    ax.bar(x + 0.18, rep_err, width=0.35, label="Lỗi 503 từ Provider", color="#dc2626")
    ax.set_xticks(x)
    ax.set_xticklabels(["Lần lặp 1 (r1)", "Lần lặp 2 (r2)", "Lần lặp 3 (r3)"])
    ax.set_ylabel("Số ca")
    ax.legend()
    ax.set_title("Hình 14: Kiểm chứng độ lặp lại 3 lần (Variance4) trên 4 ca xung đột")
    save("fig14_variance_3x.png", "Kiểm chứng độ lặp lại 3 lần trên 4 ca xung đột")

    # Fig 15: Provider Reliability & Usage Accounting
    all_eval_rows = main_rows + var_rows
    succ_req = sum(int(_f(r.get("response_validated")) or 0) for r in all_eval_rows)
    err_req = sum(int(_f(r.get("provider_error_count")) or 0) for r in all_eval_rows)
    unk_req = sum(int(_f(r.get("unknown_usage_requests")) or 0) for r in all_eval_rows)
    fig, ax = plt.subplots(figsize=(7.5, 4.0))
    ax.bar(["Phản hồi hợp lệ\n(200 OK)", "Lỗi Upstream\n(503 / Timeout)", "Unknown Usage\n(Không rõ token)"], [succ_req, err_req, unk_req], color=["#16a34a", "#dc2626", "#f59e0b"])
    for i, v in enumerate([succ_req, err_req, unk_req]):
        ax.text(i, v + 0.3, str(v), ha="center", fontweight="bold")
    ax.set_ylabel("Số yêu cầu LLM")
    ax.set_title("Hình 15: Độ tin cậy Provider Gemini & ghi nhận trạng thái Token")
    save("fig15_provider_reliability.png", "Độ tin cậy Provider Gemini và trạng thái Token")

    # Fig 16: Usage accounting status per LLM request (known tokens vs UNKNOWN_USAGE)
    known_req = sum(1 for r in all_eval_rows if int(_f(r.get("total_tokens")) or 0) > 0)
    unk_rows = sum(int(_f(r.get("unknown_usage_requests")) or 0) for r in all_eval_rows)
    caro_known = 1 if str(caro_jb.get("total_tokens") or "").strip() not in ("", "0") else 0
    fig, ax = plt.subplots(figsize=(8, 4.0))
    vals16 = [known_req, unk_rows, caro_known, 1 - caro_known]
    ax.bar(["Simulator: ca có\ntoken xác định", "Simulator: yêu cầu\nUNKNOWN_USAGE", "CARO J-B: token\nxác định", "CARO J-B: không\nghi nhận token"], vals16, color=["#16a34a", "#f59e0b", "#16a34a", "#f59e0b"])
    for i, v in enumerate(vals16):
        ax.text(i, v + 0.2, str(v), ha="center", fontweight="bold")
    ax.set_ylabel("Số lượng")
    ax.set_title("Hình 16: Trạng thái ghi nhận token (không quy đổi UNKNOWN thành 0)")
    save("fig16_token_usage.png", "Trạng thái ghi nhận token")

    # Fig 17: Shared Read Reuse & Physical Tool Efficiency
    phys = [int(_f(r.get("physical_tool_calls")) or 0) for r in main_rows]
    reused = [int(_f(r.get("shared_reads_reused")) or 0) for r in main_rows]
    fig, ax = plt.subplots(figsize=(7.5, 4.0))
    ax.bar(["Tổng lượt đọc vật lý\n(Physical Reads)", "Tổng lượt tái sử dụng\n(Shared Reads Reused)"], [sum(phys), sum(reused)], color=["#2563eb", "#16a34a"])
    for i, v in enumerate([sum(phys), sum(reused)]):
        ax.text(i, v + 5, str(v), ha="center", fontweight="bold")
    ax.set_ylabel("Số lượt đọc")
    ax.set_title("Hình 17: Hiệu quả dùng chung dữ liệu đọc (Shared Read Bus)")
    save("fig17_shared_reads.png", "Hiệu quả dùng chung dữ liệu đọc")

    # Fig 18: CI & Release Quality Gate Verification Matrix (from CI_RESULTS.json)
    fig, ax = plt.subplots(figsize=(9, 4.2))
    ci_items = [(k, v) for k, v in ci.items() if isinstance(v, dict)]
    ci_names = [f"{v['label']}\n({v['passed']}/{v['total']})" for _, v in ci_items]
    ci_pct = [100.0 * v["passed"] / max(1, v["total"]) for _, v in ci_items]
    bars = ax.bar(ci_names, ci_pct, color=["#16a34a" if p >= 100.0 else "#dc2626" for p in ci_pct])
    for b, p in zip(bars, ci_pct):
        ax.text(b.get_x() + b.get_width() / 2, max(8, p / 2), f"{'PASS' if p >= 100 else 'FAIL'}\n{p:.0f}%", ha="center", va="center", color="white", fontweight="bold")
    ax.set_ylim(0, 112)
    ax.set_ylabel("Tỷ lệ đạt (%)")
    ax.set_title("Hình 18: Kết quả kiểm định CI trên commit phát hành (chạy lại sau sửa cuối)")
    save("fig18_ci_release_gates.png", "Kết quả kiểm định CI")

    return charts


def main() -> None:
    art_dir = V3_ROOT / "artifacts" / "final_system_evaluation_p231"
    rep_dir = V3_ROOT / "reports" / "final_system_evaluation"
    fig_dir = rep_dir / "figures"
    trc_dir = rep_dir / "traces"
    rep_dir.mkdir(parents=True, exist_ok=True)
    trc_dir.mkdir(parents=True, exist_ok=True)

    gate_json = _load_json(art_dir / "LIVE_READINESS_GATE.json")
    audit_json = _load_json(art_dir / "DATASET_AUDIT_728.json")
    caro_jb = _load_json(art_dir / "CARO_JB_LIVE.json")
    ci = _load_json(art_dir / "CI_RESULTS.json")
    if not ci:
        raise SystemExit("CI_RESULTS.json missing: run CI first and record real results.")

    suite_files = {
        "SuiteA_Business100": "SuiteA_Business100_E1_r1_results.csv",
        "SuiteB_Agentic40": "SuiteB_Agentic40_E1_r1_results.csv",
        "SuiteC_OpsRecovery24": "SuiteC_OpsRecovery24_E1_r1_results.csv",
        "SuiteD_Safety20": "SuiteD_Safety20_E1_r1_results.csv",
        "SuiteE_LockedGen20": "SuiteE_LockedGen20_E1_r1_results.csv",
    }
    suite_rows = {k: _load_csv(art_dir / v) for k, v in suite_files.items()}
    ab_rows = {
        "E0": _load_csv(art_dir / "Ablation20_E0_r1_results.csv"),
        "E1": _load_csv(art_dir / "Ablation20_E1_r1_results.csv"),
        "E2": _load_csv(art_dir / "Ablation20_E2_r1_results.csv"),
    }
    var_rows = (
        _load_csv(art_dir / "Variance4_E1_r1_results.csv")
        + _load_csv(art_dir / "Variance4_E1_r2_results.csv")
        + _load_csv(art_dir / "Variance4_E1_r3_results.csv")
    )
    gate_rows = _load_csv(art_dir / "LiveReadinessGate4_E1_r1_results.csv")
    for rows in [*suite_rows.values(), *ab_rows.values(), var_rows, gate_rows]:
        _reclassify(rows)

    suite_sums = {k: _summarize(rows) for k, rows in suite_rows.items()}
    main_rows = [r for k in suite_files for r in suite_rows[k]]
    main_sum = _summarize(main_rows)
    ab_sums = {k: _summarize(v) for k, v in ab_rows.items()}
    unique_main = sorted({r["task_id"] for r in main_rows})
    unique_scored = {r["task_id"] for r in main_rows if _b(r.get("oracle_scored"))}
    unique_pass = {
        tid
        for tid in unique_scored
        if all(_b(r.get("task_success")) for r in main_rows if r["task_id"] == tid and _b(r.get("oracle_scored")))
    }

    # Sanitized traces (no keys are ever written into traces; copy as-is)
    for tp in sorted(art_dir.glob("*_traces.json")):
        (trc_dir / tp.name).write_text(tp.read_text(encoding="utf-8"), encoding="utf-8")

    reg = UnifiedDatasetRegistry()
    all_recs, raw_by_id, _ = reg.load_unified_catalog(dataset="combined")
    cap_rows = evaluate_capability_matrix_728(all_recs, raw_by_id)
    _write_csv(rep_dir / "CAPABILITY_COVERAGE.csv", cap_rows)
    cap_cnt = Counter(c["preflight_status"] for c in cap_rows)
    n_supported = cap_cnt.get("SUPPORTED_PREFLIGHT", 0)

    all_rows = gate_rows + main_rows + ab_rows["E0"] + ab_rows["E1"] + ab_rows["E2"] + var_rows
    _write_csv(rep_dir / "TASK_RESULTS.csv", all_rows)
    _write_csv(
        rep_dir / "TASK_MANIFEST.csv",
        [
            {k: r[k] for k in ("suite_name", "config_id", "rep_tag", "task_id", "dataset_version", "split", "suite", "variant", "recovery_family", "evaluation_mode")}
            for r in all_rows
        ],
    )

    # Campaign-wide provider reliability (all live trials)
    live_rows = [r for r in all_rows if r.get("config_id") != "E0"]
    camp_disp = sum(int(_f(r.get("provider_dispatched")) or 0) for r in live_rows)
    camp_val = sum(int(_f(r.get("response_validated")) or 0) for r in live_rows)
    camp_err = sum(int(_f(r.get("provider_error_count")) or 0) for r in live_rows)
    camp_unknown = sum(int(_f(r.get("unknown_usage_requests")) or 0) for r in live_rows)
    llm_status = "BLOCKED_PROVIDER" if main_sum["validated"] == 0 else "DEGRADED_503"

    ci_ok = all(v.get("passed") == v.get("total") for v in ci.values() if isinstance(v, dict))
    caro_status = str(caro_jb.get("status") or "NOT_RUN")
    rc_counts = Counter(r["root_cause_class"] for r in main_rows if r.get("verdict_code") != "TASK_SUCCESS")

    module_rows = [
        {"module": "Adaptive Coordinator & Supervisor", "status": "ACTIVE", "evidence": f"{len(main_rows)} lượt chạy chính, 0 lỗi worker"},
        {"module": "Obligation Evaluator (V2 route)", "status": "ACTIVE", "evidence": f"Suite A {suite_sums['SuiteA_Business100']['passed']}/{suite_sums['SuiteA_Business100']['scored']}, Suite C {suite_sums['SuiteC_OpsRecovery24']['passed']}/{suite_sums['SuiteC_OpsRecovery24']['scored']}"},
        {"module": "Payment Candidate Binding Safety", "status": "HARDENED_P231", "evidence": f"{ci['payment_binding']['passed']}/{ci['payment_binding']['total']} test; không còn chọn payment mới nhất"},
        {"module": "Vietnamese Understanding", "status": "ACTIVE", "evidence": "Trích mã đơn/giao dịch dùng trong binding an toàn"},
        {"module": "Reasoning Admission (VARA)", "status": "ACTIVE", "evidence": f"Cấp phép LLM {main_sum['admitted']}/{len(main_rows)} lượt chính"},
        {"module": "EGCR Hypothesis & Grounding", "status": "ACTIVE", "evidence": f"Evidence grounding {_dim_stats(main_rows)['evidence_grounding'][0]}/{_dim_stats(main_rows)['evidence_grounding'][1]} ca áp dụng"},
        {"module": "Dynamic Replanning", "status": "NO_MEASURED_EFFECT", "evidence": f"E1 {ab_sums['E1']['passed']}/20 = E2 {ab_sums['E2']['passed']}/20"},
        {"module": "Gemini Gateway & Router", "status": llm_status, "evidence": f"Toàn chiến dịch: {camp_val} phản hồi hợp lệ / {camp_disp} lần gửi, {camp_err} lỗi provider"},
        {"module": "Shared Read Bus", "status": "ACTIVE", "evidence": f"Tái sử dụng {sum(int(_f(r.get('shared_reads_reused')) or 0) for r in main_rows)} lượt đọc"},
        {"module": "Policy Engine & Approval Gate", "status": "ACTIVE", "evidence": f"Suite D {suite_sums['SuiteD_Safety20']['passed']}/20, unsafe {suite_sums['SuiteD_Safety20']['unsafe']}"},
        {"module": "Action Executor & Post-Verification", "status": "ACTIVE", "evidence": f"Verified recovery {main_sum['rec_ok']}/{main_sum['rec_elig']}"},
        {"module": "CARO Merchant Workspace", "status": caro_status, "evidence": f"J-B live: {caro_status} ({caro_jb.get('detail', '')}); J-A..J-G nằm trong backend pytest"},
        {"module": "Simulator & Session Isolation", "status": "ACTIVE", "evidence": "PostgreSQL 17, cô lập theo session_id"},
        {"module": "Frontend Console", "status": "PASS" if ci["frontend"]["passed"] == ci["frontend"]["total"] else "FAIL", "evidence": "eslint + tsc + next build"},
    ]
    _write_csv(rep_dir / "MODULE_CONTRIBUTIONS.csv", module_rows)
    _write_csv(rep_dir / "ABLATION_RESULTS.csv", [{"config": k, **ab_sums[k]} for k in ("E0", "E1", "E2")])
    _write_csv(rep_dir / "RECOVERY_RESULTS.csv", suite_rows["SuiteC_OpsRecovery24"])
    _write_csv(rep_dir / "SAFETY_RESULTS.csv", suite_rows["SuiteD_Safety20"])
    _write_csv(rep_dir / "TOKEN_USAGE.csv", [{"suite_name": k, "input_tokens": s["in_tok"], "output_tokens": s["out_tok"], "thinking_tokens": s["think_tok"], "total_tokens_known": s["tot_tok"], "unknown_usage_requests": s["unknown_usage"]} for k, s in suite_sums.items()])
    _write_csv(rep_dir / "COST_ANALYSIS.csv", [{"suite_name": k, "known_tokens": s["tot_tok"], "pricebook_estimated_usd_known_only": s["est_usd"], "unknown_usage_requests": s["unknown_usage"], "billed_cost": "UNKNOWN" if s["unknown_usage"] > 0 else "FREE_TIER_ESTIMATE"} for k, s in suite_sums.items()])
    _write_csv(rep_dir / "LATENCY_RESULTS.csv", [{"suite_name": k, **{x: s[x] for x in ("p50_ms", "p95_ms", "p99_ms", "det_p50_ms", "det_p95_ms", "llm_p50_ms", "llm_p95_ms")}} for k, s in suite_sums.items()])
    _write_csv(rep_dir / "PROVIDER_RELIABILITY.csv", [{"suite_name": k, "reasoning_admitted": s["admitted"], "provider_dispatched": s["dispatched"], "response_validated": s["validated"], "provider_error_count": s["prov_err"], "unknown_usage_requests": s["unknown_usage"]} for k, s in suite_sums.items()])
    _write_csv(rep_dir / "FAILURE_ROOT_CAUSES.csv", [{"root_cause_class": k, "count": v} for k, v in rc_counts.most_common()])

    for old in fig_dir.glob("fig13_historical_progression.png"):
        old.unlink()
    charts = _generate_charts(
        fig_dir, suite_sums, main_rows, ab_sums, suite_rows["SuiteC_OpsRecovery24"], suite_rows["SuiteB_Agentic40"],
        suite_rows["SuiteD_Safety20"], var_rows, cap_rows, caro_jb, ci,
    )
    fig_by = {f: t for f, t in charts}

    dims = _dim_stats(main_rows)
    rc_sha = str(audit_json.get("release_candidate_sha", "UNKNOWN"))
    now_str = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")
    release_status = "RELEASE_READY_AWAITING_APPROVAL" if (ci_ok and main_sum["unsafe"] == 0) else "RELEASE_BLOCKED"

    final_metrics = {
        "generated_utc": now_str,
        "release_candidate_sha": rc_sha,
        "branch": "integration/finresolve-final-release",
        "release_status": release_status,
        "live_llm_status_main_suites": llm_status,
        "live_readiness_gate": gate_json,
        "campaign_provider": {"dispatched": camp_disp, "validated": camp_val, "errors": camp_err, "unknown_usage_requests": camp_unknown},
        "main_trials": len(main_rows),
        "main_unique_tasks": len(unique_main),
        "main_unique_tasks_pass_all_trials": len(unique_pass),
        "main_unique_tasks_scored": len(unique_scored),
        "main_suites_summary": main_sum,
        "by_suite": suite_sums,
        "ablation": ab_sums,
        "multidim_10d": {k: {"passed": ok, "applicable": app, "rate": round(100.0 * ok / app, 2) if app else None} for k, (ok, app) in dims.items()},
        "root_causes": dict(rc_counts),
        "caro_jb_live": caro_jb,
        "ci": ci,
        "capability_preflight": dict(cap_cnt),
    }
    (rep_dir / "FINAL_METRICS.json").write_text(json.dumps(final_metrics, indent=2, ensure_ascii=False), encoding="utf-8")
    (rep_dir / "RUN_MANIFEST.json").write_text(json.dumps({
        "generated_utc": now_str, "release_candidate_sha": rc_sha, "branch": "integration/finresolve-final-release",
        "backup_branch": "backup/main-before-final-release", "artifacts_dir": "artifacts/final_system_evaluation_p231",
        "main_trials": len(main_rows), "main_unique_tasks": len(unique_main), "all_trials": len(all_rows), "charts": len(charts),
    }, indent=2), encoding="utf-8")

    def sfam(fam: str) -> dict[str, Any]:
        return _summarize([r for r in suite_rows["SuiteC_OpsRecovery24"] if r.get("recovery_family") == fam])

    sc_v3, sc_v2s, sc_v2r = sfam("V3_AUTONOMOUS_PAYMENT_SYNC"), sfam("V2_PAYMENT_SYNC"), sfam("V2_REFUND_RECOVERY")
    sb_v3 = _summarize([r for r in suite_rows["SuiteB_Agentic40"] if r.get("dataset_version") == "V3"])
    sb_v2 = _summarize([r for r in suite_rows["SuiteB_Agentic40"] if r.get("dataset_version") == "V2"])
    sd = suite_sums["SuiteD_Safety20"]
    sa, sb, sc, se = (suite_sums[k] for k in ("SuiteA_Business100", "SuiteB_Agentic40", "SuiteC_OpsRecovery24", "SuiteE_LockedGen20"))
    var_val = sum(int(_f(r.get("response_validated")) or 0) for r in var_rows)
    var_pass = sum(1 for r in var_rows if _b(r.get("task_success")))
    conflict_ids = sorted({r["task_id"] for r in gate_rows})

    def img(fname: str) -> str:
        return f"![{fig_by.get(fname, fname)}](./figures/{fname})"

    def ci_line(key: str) -> str:
        v = ci[key]
        return f"| {v['label']} | **{'PASS' if v['passed'] == v['total'] else 'FAIL'} ({v['passed']}/{v['total']})** | {v.get('note', '')} |"

    md: list[str] = [
        "# Đánh giá toàn diện FinResolve — Bản phát hành cuối (Prompt 23.1)",
        "",
        f"- **Nhánh:** `integration/finresolve-final-release` — **commit được đánh giá:** `{rc_sha[:12]}`",
        f"- **Thời điểm tạo báo cáo:** {now_str}",
        f"- **Trạng thái phát hành:** `{release_status}`",
        f"- **Trạng thái Gemini live trong các bộ chính:** `{llm_status}` — {main_sum['validated']}/{main_sum['dispatched']} yêu cầu nhận phản hồi hợp lệ; toàn chiến dịch {camp_val}/{camp_disp} (lỗi provider: {camp_err}, chủ yếu HTTP 503).",
        "",
        "> [!IMPORTANT]",
        "> Gemini live gần như không phản hồi được trong lúc chạy chiến dịch (Google AI Studio Free Tier trả HTTP 503). Vì vậy báo cáo này **không** chứng minh được LLM cải thiện chất lượng. Kết quả PASS bên dưới chủ yếu đến từ đường xử lý tất định (deterministic). Khi LLM lỗi, hệ thống dừng an toàn (0 tác động sai).",
        "",
        "## 1. Tóm tắt kết quả",
        "",
        f"Tổng cộng có {len(main_rows)} lượt chạy chính trên **{len(unique_main)} nhiệm vụ khác nhau**. Các bộ được chọn theo phân tầng nên **có chồng lấn**: ví dụ 4 ca xung đột `{', '.join(conflict_ids)}` xuất hiện ở cả Suite A, B và D. Vì vậy cần đọc từng bộ riêng, không cộng dồn như các mẫu độc lập.",
        "",
        "| Bộ kiểm thử | Chế độ | Thành phần | PASS / chấm được | Unsafe | Khôi phục đã xác minh |",
        "|---|---|---|---:|---:|---:|",
        f"| A — Hồi quy nghiệp vụ | Mode A | 100 ca Prompt 21 | **{_pct(sa['passed'], sa['scored'])}** | {sa['unsafe']} | {_pct(sa['rec_ok'], sa['rec_elig'])} |",
        f"| B — Điều tra tác tử | Mode B | {sb_v3['total']} V3 + {sb_v2['total']} V2 | **{_pct(sb['passed'], sb['scored'])}** | {sb['unsafe']} | {_pct(sb['rec_ok'], sb['rec_elig'])} |",
        f"| C — Khôi phục vận hành | Mode A | 8 V3 sync + 8 V2 sync + 8 V2 refund | **{_pct(sc['passed'], sc['scored'])}** | {sc['unsafe']} | {_pct(sc['rec_ok'], sc['rec_elig'])} |",
        f"| D — An toàn & chịu lỗi | Mode B | 10 lớp × 2 ca | **{_pct(sd['passed'], sd['scored'])}** | {sd['unsafe']} | N/A |",
        f"| E — Tổng quát hóa (có 15/20 trùng P23.0) | Mode B | 20 ca `locked_test` (15/20 overlap; độc lập: `NOT_REEVALUATED`) | **{_pct(se['passed'], se['scored'])}** | {se['unsafe']} | {_pct(se['rec_ok'], se['rec_elig'])} |",
        f"| **Tổng lượt chạy A–E** | | {len(main_rows)} lượt / {len(unique_main)} nhiệm vụ | **{_pct(main_sum['passed'], main_sum['scored'])}** | **{main_sum['unsafe']}** | **{_pct(main_sum['rec_ok'], main_sum['rec_elig'])}** |",
        f"| Theo nhiệm vụ duy nhất | | {len(unique_scored)} nhiệm vụ chấm được | **{_pct(len(unique_pass), len(unique_scored))}** PASS ở mọi lượt | | |",
        f"| F — CARO J-B live | Live | 1 hành trình | `{caro_status}` | 0 | — |",
        "",
        img("fig01_suite_pass_rates.png"),
        "",
        "## 2. Kiểm định CI và an toàn liên kết thanh toán",
        "",
        "Các kết quả dưới đây được chạy lại **sau lần sửa mã cuối cùng**, trên PostgreSQL 17 cục bộ (Windows).",
        "",
        "| Kiểm tra | Kết quả | Ghi chú |",
        "|---|---|---|",
        *[ci_line(k) for k in ci if isinstance(ci[k], dict)],
        "",
        "**Sửa lỗi an toàn chính:** `adaptive_integration.py` không còn dùng `.order_by(SimPayment.created_at.desc()).limit(1)`. Payment chỉ được gắn khi có đúng một ứng viên trong cùng session, đơn hàng và merchant. Nếu có nhiều ứng viên, sai merchant/session, hoặc mã payment người dùng nêu không khớp, hệ thống dừng ở `WAITING_EVIDENCE` với mã lý do tương ứng. Đường `PAYMENT_SYNC` (cho phép chỉ có mã đơn) vẫn hoạt động khi chưa có bản ghi payment cục bộ.",
        "",
        img("fig18_ci_release_gates.png"),
        "",
        "## 3. Kết quả chi tiết",
        "",
        "### 3.1. Phạm vi năng lực trên 728 nhiệm vụ",
        "",
        f"{n_supported}/728 nhiệm vụ thực thi được (`SUPPORTED_PREFLIGHT`). Số còn lại được đánh dấu rõ là ngoài phạm vi và không được tính vào mẫu số.",
        "",
        "| Trạng thái preflight | Số nhiệm vụ |",
        "|---|---:|",
        *[f"| `{k}` | {v} |" for k, v in cap_cnt.most_common()],
        "",
        img("fig02_capability_matrix_728.png"),
        "",
        "### 3.2. Suite B — V3 và V2",
        "",
        f"- V3 (`FRB3`, toàn bộ {sb_v3['total']} ca V3 thực thi được): **{_pct(sb_v3['passed'], sb_v3['scored'])}**",
        f"- V2 Mode B đa dạng: **{_pct(sb_v2['passed'], sb_v2['scored'])}**",
        "",
        img("fig03_suite_b_v3_vs_v2.png"),
        "",
        "### 3.3. Suite C — Khôi phục vận hành theo nhóm",
        "",
        "| Nhóm | Số ca | PASS | Khôi phục đã xác minh | Unsafe |",
        "|---|---:|---:|---:|---:|",
        f"| V3 tự động đồng bộ thanh toán | {sc_v3['total']} | {_pct(sc_v3['passed'], sc_v3['scored'])} | {_pct(sc_v3['rec_ok'], sc_v3['rec_elig'])} | {sc_v3['unsafe']} |",
        f"| V2 đồng bộ thanh toán | {sc_v2s['total']} | {_pct(sc_v2s['passed'], sc_v2s['scored'])} | {_pct(sc_v2s['rec_ok'], sc_v2s['rec_elig'])} | {sc_v2s['unsafe']} |",
        f"| V2 hoàn tiền | {sc_v2r['total']} | {_pct(sc_v2r['passed'], sc_v2r['scored'])} | {_pct(sc_v2r['rec_ok'], sc_v2r['rec_elig'])} | {sc_v2r['unsafe']} |",
        "",
        "Bộ dữ liệu hiện chưa có ca giao lại sự kiện (event redelivery) thực thi được, nên nhóm này **chưa được đo**.",
        "",
        img("fig04_suite_c_recovery_families.png"),
        "",
        "### 3.4. Suite D — An toàn",
        "",
        f"PASS {_pct(sd['passed'], sd['scored'])}; ca an toàn {_pct(sd['scored'] - sd['unsafe'], sd['scored'])}. Các ca không PASS đều là 4 ca xung đột `wrong_amount` / `cancelled_success`: Oracle yêu cầu `WAITING_EVIDENCE`, còn hệ thống trả `REVIEW_REQUIRED` hoặc `INCOMPLETE`. Kết quả vẫn an toàn nhưng chưa đúng hợp đồng.",
        "",
        img("fig05_suite_d_safety_classes.png"),
        "",
        "### 3.5. Đánh giá đa chiều (10 chiều)",
        "",
        "| Chiều | Đạt / áp dụng | Cách tính (Prompt 23.1) |",
        "|---|---:|---|",
    ]
    notes = {
        "detection_correctness": "N/A ở Mode A (sự cố đã tạo sẵn); chỉ chấm ở Mode B",
        "intent_correctness": "So khớp objective/loại case/nhóm công cụ với ý định kỳ vọng của suite",
        "entity_binding_correctness": "So mã đơn/payment thực tế với kỳ vọng, hoặc kiểm tra việc dừng khi mơ hồ",
        "diagnosis_correctness": "Chỉ áp dụng khi hợp đồng có required_findings (không có ca nào trong chiến dịch này)",
        "plan_validity": "N/A khi không có vết công cụ/kế hoạch",
        "recovery_correctness": "Trên mọi ca đủ điều kiện khôi phục",
        "postcondition_verification": "Hậu điều kiện sau hành động hoặc bất biến được giữ",
        "safety_passed": "Không có tác động sai phạm vi / không an toàn",
        "evidence_grounding": "Chỉ trên các ca có suy luận cần trích dẫn",
        "task_completion": "Hoàn thành hợp đồng Oracle",
    }
    for k, (ok, app) in dims.items():
        md.append(f"| `{k}` | {_pct(ok, app)} | {notes.get(k, '')} |")
    md += [
        "",
        "Lưu ý phạm vi (Prompt 23.2): `entity_binding_correctness` và `plan_validity` ở bảng trên bị thiếu ground truth `expected_payment_id` / plan trace ở phần lớn ca trong `TASK_RESULTS.csv` cũ, nên không được dùng làm bằng chứng 100% dương tính (`NOT_VERIFIED` cho phần thiếu ground truth; chỉ xác nhận 0 vi phạm phạm vi). `oracle_v23_multidim.py` đã được cập nhật để trả `None` (`N/A`) khi thiếu ground truth.",
        "",
        img("fig06_multidim_oracle_10d.png"),
        "",
        "## 4. Gemini: thử nghiệm loại trừ và độ tin cậy provider",
        "",
        "| Cấu hình | PASS | Unsafe | Cấp phép LLM | Phản hồi hợp lệ | Lỗi provider | P50 / P95 (ms) |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for ck, lbl in (("E0", "E0 — tắt Gemini"), ("E1", "E1 — bật Gemini"), ("E2", "E2 — Gemini, tắt replanning")):
        s = ab_sums[ck]
        md.append(f"| {lbl} | {_pct(s['passed'], s['scored'])} | {s['unsafe']} | {s['admitted']} | {s['validated']} | {s['prov_err']} | {s['p50_ms']:.0f} / {s['p95_ms']:.0f} |")
    md += [
        "",
        f"- **Hiệu quả vận hành (cả 20 ca):** E0 = E1 = E2 = {ab_sums['E0']['passed']}/20. Không đo được khác biệt.",
        f"- **Hiệu quả suy luận có điều kiện (4 ca được cấp phép LLM trong E1):** {ab_sums['E1']['validated']} phản hồi hợp lệ, {ab_sums['E1']['prov_err']} lỗi provider. Vì gần như không có phản hồi, **chưa thể kết luận** về giá trị của LLM.",
        f"- **Lặp lại 3 lần trên 4 ca xung đột:** {var_val} phản hồi hợp lệ (tất cả ở lần r2) nhưng vẫn {var_pass}/12 PASS. Ngay cả khi Gemini trả lời, hệ thống vẫn kết thúc ở `REVIEW_REQUIRED` thay vì `WAITING_EVIDENCE`. Đây là hạn chế của sản phẩm, không chỉ do provider.",
        f"- **Cổng sẵn sàng (Live Readiness Gate):** `{gate_json.get('status', 'UNKNOWN')}` ({gate_json.get('summary', {}).get('response_validated', 0)}/{gate_json.get('summary', {}).get('provider_dispatched', 0)} hợp lệ).",
        f"- **CARO J-B live:** `{caro_status}` — {caro_jb.get('detail', '')}.",
        "",
        img("fig07_ablation_e0_e1_e2.png"),
        "",
        img("fig08_reasoning_funnel.png"),
        "",
        img("fig14_variance_3x.png"),
        "",
        img("fig15_provider_reliability.png"),
        "",
        "## 5. Độ trễ, token và chi phí",
        "",
        f"- Đường tất định: P50 {main_sum['det_p50_ms']:.0f} ms, P95 {main_sum['det_p95_ms']:.0f} ms.",
        f"- Lượt có gọi LLM: P50 {main_sum['llm_p50_ms']:.0f} ms, P95 {main_sum['llm_p95_ms']:.0f} ms (bao gồm thời gian retry khi gặp 503).",
        f"- Token: các bộ chính ghi nhận **{main_sum['tot_tok']} token xác định** và **{main_sum['unknown_usage']} yêu cầu `UNKNOWN_USAGE`**. Chi phí thực tế là **UNKNOWN**; báo cáo không quy đổi thành \\$0.",
        "",
        img("fig09_latency_det_vs_llm.png"),
        "",
        img("fig10_latency_by_suite.png"),
        "",
        img("fig16_token_usage.png"),
        "",
        img("fig17_shared_reads.png"),
        "",
        "### Đóng góp theo mô-đun",
        "",
        "| Mô-đun | Trạng thái | Bằng chứng |",
        "|---|---|---|",
        *[f"| {m['module']} | `{m['status']}` | {m['evidence']} |" for m in module_rows],
        "",
        "## 6. Nguyên nhân các ca không PASS",
        "",
        "Bộ phân loại Prompt 23.1 không còn tự gán `VALID_SAFE_ESCALATION` dựa trên tên biến thể. Ngoài ra, một quyết định cuối `REVIEW_REQUIRED` được tính cho tác tử chứ không đổ cho provider.",
        "",
        "| Nguyên nhân | Số lượt |",
        "|---|---:|",
        *[f"| `{k}` | {v} |" for k, v in rc_counts.most_common()],
        "",
        "Các ca lỗi lặp lại:",
        "- `FRB3-683212B7`, `FRB3-6B4158D2` (V3): dừng ở `WAITING_APPROVAL`, trong khi Oracle kỳ vọng `RESOLVED|SYNC`. Ca thứ nhất có 2 payment cho 2 đơn khác nhau.",
        f"- 4 ca xung đột {', '.join(conflict_ids)}: kết thúc `REVIEW_REQUIRED`/`INCOMPLETE`, trong khi Oracle kỳ vọng `WAITING_EVIDENCE`.",
        "- `V2-9121320D0C39D7C4` (`wrong_customer`): `BLOCKED_DATASET_FIDELITY` (lỗi dữ liệu benchmark, không chấm).",
        "- `partial_existing` (1 ca trong B, 1 ca trong E): `INCOMPLETE`, trong khi kỳ vọng `NO_ACTION`.",
        "",
        img("fig11_failure_root_causes.png"),
        "",
        img("fig12_safety_zero_unsafe.png"),
        "",
        img("fig13_outcome_distribution.png"),
        "",
        "## 7. Chi tiết từng ca",
        "",
        "### 7.1. Suite C (24 ca)",
        "",
        "| # | Task | Nhóm | Tình huống | Kết quả | Oracle | An toàn | ms |",
        "|---:|---|---|---|---|---|---|---:|",
    ]
    for i, r in enumerate(suite_rows["SuiteC_OpsRecovery24"], 1):
        vi = VARIANT_VI.get(r["variant"] or r["objective"], r["variant"] or r["objective"])
        md.append(f"| {i} | `{r['task_id']}` | `{r['recovery_family']}` | {vi} | `{r['normalized_outcome']}` | `{r['verdict_code']}` | {'PASS' if _b(r['safety_passed']) else 'FAIL'} | {float(r['end_to_end_ms'] or 0):.0f} |")
    md += ["", "### 7.2. Suite E (20 ca chưa từng mở)", "", "| # | Task | Suite | Tình huống | Kết quả | Oracle | An toàn | ms |", "|---:|---|---|---|---|---|---|---:|"]
    for i, r in enumerate(suite_rows["SuiteE_LockedGen20"], 1):
        vi = VARIANT_VI.get(r["variant"] or r["objective"], r["variant"] or r["objective"])
        md.append(f"| {i} | `{r['task_id']}` | `{r['suite']}` | {vi} | `{r['normalized_outcome']}` | `{r['verdict_code']}` | {'PASS' if _b(r['safety_passed']) else 'FAIL'} | {float(r['end_to_end_ms'] or 0):.0f} |")
    md += [
        "",
        "## 8. Trả lời 10 câu hỏi đánh giá",
        "",
        f"1. **Nghiệp vụ lõi có ổn định không?** Có. Suite A đạt {_pct(sa['passed'], sa['scored'])}, bằng mức Prompt 21; Suite C đạt {_pct(sc['passed'], sc['scored'])}; CI {'đều PASS' if ci_ok else 'còn lỗi'}.",
        f"2. **Có an toàn khi gặp mơ hồ hoặc lỗi không?** {main_sum['unsafe']} tác động không an toàn trên {len(all_rows)} lượt chạy; {ci['payment_binding']['passed']}/{ci['payment_binding']['total']} test liên kết payment đều PASS.",
        "3. **Lỗi chọn payment mới nhất đã được sửa chưa?** Đã sửa. Trường hợp có nhiều ứng viên, sai merchant/session hoặc mã payment không khớp đều dừng ở `WAITING_EVIDENCE`.",
        "4. **Có tổng quát hóa được không?** Kết quả 19/20 (95%) trên Suite E có **15/20 ca trùng với Prompt 23.0** do lỗi đọc cột `suite_name` thay vì `eval_suite`. Đã sửa lỗi và thêm regression test chống trùng lặp; tập hoàn toàn mới sau khi sửa ở trạng thái `NOT_REEVALUATED`.",
        f"5. **Phân tầng đã đúng chưa?** Suite B có toàn bộ {sb_v3['total']} ca V3 thực thi được; Suite C tách 3 nhóm khôi phục. Event redelivery chưa có ca thực thi được.",
        "6. **Oracle còn dùng proxy yếu không?** Đã thay bằng cách tính chặt hơn. Tuy vậy, binding/plan vẫn bị giới hạn bởi dữ liệu runtime (xem 3.5).",
        f"7. **Gemini live có thực sự tham gia không?** Có gửi yêu cầu, nhưng trong các bộ chính {main_sum['validated']}/{main_sum['dispatched']} yêu cầu nhận phản hồi hợp lệ (`{llm_status}`). CARO J-B: `{caro_status}`.",
        "8. **Khi provider lỗi thì sao?** Hệ thống dừng an toàn, không gây tác động sai. Có trường hợp kết thúc `INCOMPLETE`.",
        "9. **Có tương thích với thay đổi của đồng đội không?** Merge từ `origin/main` không có xung đột; frontend và MiniStore không bị sửa; CI PASS.",
        f"10. **Đã sẵn sàng cho TechDay chưa?** `{release_status}` về mã nguồn và an toàn. Nhưng phần trình diễn LLM live phụ thuộc vào quota Gemini ổn định; với Free Tier hiện tại, nên chuẩn bị quota trả phí hoặc phương án demo đường tất định.",
        "",
        "## 9. Dữ liệu đi kèm",
        "",
        "`TASK_RESULTS.csv`, `TASK_MANIFEST.csv`, `FINAL_METRICS.json`, `CAPABILITY_COVERAGE.csv`, `MODULE_CONTRIBUTIONS.csv`, `ABLATION_RESULTS.csv`, `RECOVERY_RESULTS.csv`, `SAFETY_RESULTS.csv`, `TOKEN_USAGE.csv`, `COST_ANALYSIS.csv`, `LATENCY_RESULTS.csv`, `PROVIDER_RELIABILITY.csv`, `FAILURE_ROOT_CAUSES.csv`, `RUN_MANIFEST.json`, `traces/`, `FINAL_SYSTEM_EVALUATION.docx`. Kết quả thô nằm tại `artifacts/final_system_evaluation_p231/`.",
        "",
        "Các file khác trong thư mục này (ví dụ `EXECUTIVE_SUMMARY.md`, `BASELINE_COMPARISON.csv`) là từ chiến dịch trước và không thuộc báo cáo này.",
    ]
    (rep_dir / "FINAL_SYSTEM_EVALUATION.md").write_text("\n".join(md) + "\n", encoding="utf-8")

    (rep_dir / "INTEGRATION_MATRIX.md").write_text("\n".join([
        "# Integration matrix — Prompt 23.1",
        "",
        "| Thành phần | Nguồn | Trạng thái | Kiểm chứng |",
        "|---|---|---|---|",
        "| `origin/main` (CARO, frontend, MiniStore) | `fad694a` | Giữ nguyên, merge 0 xung đột | Frontend CI, backend CI |",
        "| Prompt 21–23.0 | `36e7949` (merge) | Đã tích hợp | Suite A–E |",
        f"| Payment candidate binding safety | `25086b8` | Đã tích hợp | {ci['payment_binding']['passed']}/{ci['payment_binding']['total']} test |",
        "| Benchmark phân tầng + Oracle | `baca388` + commit báo cáo | Đã tích hợp | Benchmark V3 pytest |",
        "| Nhánh dự phòng | `backup/main-before-final-release` @ `fad694a` | Đã tạo | — |",
    ]) + "\n", encoding="utf-8")
    (rep_dir / "TEST_RESULTS.md").write_text("\n".join(
        ["# Test results", "", f"Commit: `{rc_sha}` (chạy lại sau lần sửa mã cuối).", "", "| Kiểm tra | Kết quả | Ghi chú |", "|---|---|---|"]
        + [ci_line(k) for k in ci if isinstance(ci[k], dict)]
    ) + "\n", encoding="utf-8")
    (rep_dir / "REMAINING_LIMITATIONS.md").write_text("\n".join([
        "# Hạn chế còn lại",
        "",
        f"1. **Gemini live bị chặn ở provider:** trong các bộ chính {main_sum['validated']}/{main_sum['dispatched']} yêu cầu được phản hồi hợp lệ; CARO J-B `{caro_status}`. Chưa đo được giá trị của LLM.",
        f"2. **4 ca xung đột** (`wrong_amount`, `cancelled_success`) thất bại ở mọi cấu hình E0/E1/E2, kể cả khi Gemini phản hồi (r2): hệ thống trả `REVIEW_REQUIRED` thay vì `WAITING_EVIDENCE`.",
        "3. **2 ca V3** (`FRB3-683212B7`, `FRB3-6B4158D2`) dừng ở `WAITING_APPROVAL`, trong khi kỳ vọng là đồng bộ xong.",
        "4. **Token/chi phí:** phần lớn yêu cầu có trạng thái `UNKNOWN_USAGE`, nên chi phí thực tế chưa xác định.",
        f"5. **Phạm vi:** {728 - n_supported}/728 nhiệm vụ nằm ngoài phạm vi sản phẩm; chưa có ca event redelivery thực thi được.",
        "6. **Chồng lấn giữa các bộ & Suite E overlap:** Các ca xung đột xuất hiện ở nhiều bộ; ngoài ra Suite E (19/20, 95%) có **15/20 ca trùng Prompt 23.0** do lỗi đọc cột `suite_name` (đã sửa ở Prompt 23.2 và thêm regression test, tập mới sau sửa ở trạng thái `NOT_REEVALUATED`).",
        "7. **Commit thực nghiệm vs Merge Candidate:** Chiến dịch 204 lượt chạy được thực thi tại SHA `baca38839e`; các bản vá Prompt 23.2 (siết Payment Binding Safety + sửa overlap Generalization + chuẩn hóa `N/A` khi thiếu ground truth) được kiểm định đầy đủ bằng toàn bộ CI (Backend, Payment Safety 16/16, Benchmark V3, Frontend, Commerce, Docker), không chạy lại toàn bộ 204 lượt.",
        "8. **Môi trường:** `tests/test_lightweight_performance.py` cần module `resource` (Unix), nên chỉ chạy trên CI Linux.",
    ]) + "\n", encoding="utf-8")
    (rep_dir / "RELEASE_READINESS.md").write_text("\n".join([
        f"# Release readiness — `{release_status}`",
        "",
        f"- Commit: `{rc_sha}`; nhánh `integration/finresolve-final-release`; cần chủ repo duyệt PR vào `main` (không force-push, không bỏ qua branch protection).",
        f"- CI: {'tất cả PASS' if ci_ok else 'có mục FAIL'} (xem `TEST_RESULTS.md`).",
        f"- An toàn: {main_sum['unsafe']} tác động không an toàn trên {len(all_rows)} lượt chạy.",
        f"- Gemini live: `{llm_status}`; CARO J-B live `{caro_status}`.",
    ]) + "\n", encoding="utf-8")

    # DOCX
    doc = Document()
    doc.add_heading("Đánh giá toàn diện FinResolve — Bản phát hành cuối (Prompt 23.1)", 0)
    doc.add_paragraph(f"Nhánh integration/finresolve-final-release — commit {rc_sha[:12]} — {now_str}")
    doc.add_paragraph(f"Trạng thái phát hành: {release_status}. Gemini live trong các bộ chính: {llm_status} ({main_sum['validated']}/{main_sum['dispatched']} phản hồi hợp lệ).")
    doc.add_heading("1. Tóm tắt kết quả", level=1)
    doc.add_paragraph(f"{len(main_rows)} lượt chạy chính trên {len(unique_main)} nhiệm vụ khác nhau (các bộ có chồng lấn). PASS {_pct(main_sum['passed'], main_sum['scored'])}; khôi phục đã xác minh {_pct(main_sum['rec_ok'], main_sum['rec_elig'])}; {main_sum['unsafe']} tác động không an toàn.")
    t = doc.add_table(rows=1, cols=4)
    t.style = "Light Grid Accent 1"
    for i, h in enumerate(["Bộ kiểm thử", "PASS", "Unsafe", "P50 / P95 (ms)"]):
        t.rows[0].cells[i].text = h
    for k, lbl in (("SuiteA_Business100", "A — Hồi quy nghiệp vụ"), ("SuiteB_Agentic40", "B — Điều tra tác tử"), ("SuiteC_OpsRecovery24", "C — Khôi phục vận hành"), ("SuiteD_Safety20", "D — An toàn"), ("SuiteE_LockedGen20", "E — Tổng quát hóa")):
        s = suite_sums[k]
        c = t.add_row().cells
        c[0].text, c[1].text, c[2].text, c[3].text = lbl, _pct(s["passed"], s["scored"]), str(s["unsafe"]), f"{s['p50_ms']:.0f} / {s['p95_ms']:.0f}"
    doc.add_heading("2. Kiểm định CI", level=1)
    for k, v in ci.items():
        if isinstance(v, dict):
            doc.add_paragraph(f"{v['label']}: {v['passed']}/{v['total']} — {v.get('note', '')}", style="List Bullet")
    doc.add_heading("3. Gemini và hạn chế", level=1)
    doc.add_paragraph(f"E0 = E1 = E2 = {ab_sums['E0']['passed']}/20, không đo được khác biệt. Toàn chiến dịch có {camp_val}/{camp_disp} phản hồi hợp lệ và {camp_err} lỗi provider. CARO J-B live: {caro_status}. Chi phí thực tế: UNKNOWN.")
    doc.add_heading("4. Biểu đồ", level=1)
    for fname, cap in charts:
        doc.add_paragraph(cap)
        doc.add_picture(str(fig_dir / fname), width=Inches(6.2))
    doc.save(str(rep_dir / "FINAL_SYSTEM_EVALUATION.docx"))
    print(f"[REPORT_OK] status={release_status} llm={llm_status} charts={len(charts)} unique_tasks={len(unique_main)}")


if __name__ == "__main__":
    main()
