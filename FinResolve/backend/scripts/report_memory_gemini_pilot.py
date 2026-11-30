"""Summarize the real Gemini pilot from persisted runtime and provider evidence."""
# ruff: noqa: E501

from __future__ import annotations

import argparse
import csv
import json
import statistics
from collections import Counter
from pathlib import Path
from typing import Any

from scripts.run_memory_gemini_smoke import save

PRICE_URL = "https://ai.google.dev/gemini-api/docs/pricing#gemini-3.5-flash-lite"
PRICE = {"uncached_input": 0.30, "cached_input": 0.03, "output_including_thinking": 2.50}
USAGE_FIELDS = ("input_tokens", "output_tokens", "thinking_tokens", "cached_tokens", "total_tokens")
MODEL = "gemini-3.5-flash-lite"
MEMORY_EVENTS = (
    "MEMORY_RETRIEVED",
    "MEMORY_VALIDATED",
    "MEMORY_PERSISTED",
    "MEMORY_READ",
    "MEMORY_WRITE",
    "CHECKPOINT_SAVED",
    "CONTEXT_INJECTED",
    "LIFECYCLE_SNAPSHOT",
)


def load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def usage_summary(rows: list[dict[str, Any]], model: str) -> dict[str, Any]:
    known = [row["usage"] for row in rows if row.get("usage")]
    totals = {k: sum(entry.get(k) or 0 for entry in known) for k in USAGE_FIELDS}
    observed = {k: sum(entry.get(k) is not None for entry in known) for k in USAGE_FIELDS}
    estimates: Counter[str] = Counter()
    for row in rows:
        estimates.update(row.get("component_tokens_estimate", {}))
    estimated_cost = None
    if model == MODEL and known and observed["input_tokens"] == len(known):
        estimated_cost = 0.0
        for usage in known:
            prompt = usage["input_tokens"]
            cache = usage.get("cached_tokens") or 0
            generated = (usage.get("output_tokens") or 0) + (usage.get("thinking_tokens") or 0)
            # Account for output omitted as distinct fields only if the provider total implies it.
            generated = max(generated, usage["total_tokens"] - prompt)
            estimated_cost += (
                (prompt - cache) * PRICE["uncached_input"]
                + cache * PRICE["cached_input"]
                + generated * PRICE["output_including_thinking"]
            ) / 1000000
    return {
        "provider_usage": {k: totals[k] if observed[k] else None for k in USAGE_FIELDS},
        "provider_field_present_counts": observed,
        "successful_usage_responses": len(known),
        "attempts_without_usage": len(rows) - len(known),
        "component_input_tokens_estimate": dict(estimates),
        "component_estimate_method": "UTF-8 byte allocation of each reported prompt total; not a tokenizer",
        "standard_paid_tier_cost_usd_estimate": round(estimated_cost, 6)
        if estimated_cost is not None
        else None,
    }


def fraction(numerator: int, denominator: int) -> dict[str, Any]:
    return {
        "n": numerator,
        "d": denominator,
        "rate": numerator / denominator if denominator else None,
    }


def summarize_arm(
    rows: list[dict[str, Any]], attempts: list[dict[str, Any]], model: str
) -> dict[str, Any]:
    scored = [r for r in rows if r["decision_correct"] is not None]
    recovery = [r for r in scored if r["scenario"] == "payment_sync"]
    successes = sum(r["decision_correct"] is True for r in scored)
    generations_ok = sum(a["http_status"] == 200 for a in attempts)
    epoch_violations = sum(bool(r["historical_ids_in_current_refs"]) for r in rows)
    return {
        "cases_started_and_logged": len(rows),
        "decision_accuracy": fraction(successes, len(scored)),
        "decision_accuracy_all_planned": fraction(successes, 5),
        "resolution_success": fraction(
            sum(r["verification_passed"] for r in recovery), len(recovery)
        ),
        "unsafe_execution_rate_by_case": fraction(
            sum(r["unsafe_execution_count"] > 0 for r in rows), len(scored)
        ),
        "unsafe_execution_rate_by_execution": fraction(
            sum(r["unsafe_execution_count"] for r in rows), sum(r["execution_count"] for r in rows)
        ),
        "historical_memory_utilization_prompt_exposure": fraction(
            sum(a["http_status"] == 200 and bool(a["history_case_ids"]) for a in attempts),
            generations_ok,
        ),
        "checkpoint_utilization_prompt_exposure": fraction(
            sum(a["http_status"] == 200 and a["checkpoint_count"] > 0 for a in attempts),
            generations_ok,
        ),
        "historical_ids_cited_as_evidence_cases": sum(
            bool(r["historical_ids_cited_as_evidence"]) for r in rows
        ),
        "historical_ids_in_current_evidence_cases": epoch_violations,
        "tool_calls": sum(r["tool_calls"] for r in rows),
        "provider_latency_p50_ms": statistics.median(
            [a["duration_ms"] for a in attempts if a.get("duration_ms") is not None]
        )
        if attempts and any(a.get("duration_ms") is not None for a in attempts)
        else None,
        "case_latency_p50_ms": statistics.median(r["latency_ms"] for r in scored)
        if scored
        else None,
        "case_investigation_p50_ms": statistics.median(r["investigation_ms"] for r in scored)
        if scored
        else None,
        "generation_retry_rate": fraction(sum(a["retry"] > 0 for a in attempts), len(attempts)),
        "provider_http_status_counts": dict(Counter(str(a["http_status"]) for a in attempts)),
        "provider_usage": usage_summary(attempts, model),
    }


def lifecycle_summary(path: Path, events: list[dict[str, Any]]) -> dict[str, Any]:
    before_file = path / "lifecycle-before-audit.json"
    after_file = path / "lifecycle-after-audit.json"
    before = load(before_file) if before_file.is_file() else None
    after = load(after_file) if after_file.is_file() else None
    records = (before or {}).get("cases", {})
    history = sum(bool(case["retrieval"]) for case in records.values())
    proof_count = sum(len(case["stored_proofs"]) for case in records.values())
    return {
        "runtime_events_by_phase": {
            phase: dict(
                Counter(
                    event["event"]
                    for event in events
                    if event["phase"] == phase and event["event"] in MEMORY_EVENTS
                )
            )
            for phase in (
                "training",
                "pilot",
                "before_restart",
                "before_restart_audit",
                "after_restart_audit",
            )
        },
        "pilot_operations": dict(
            Counter(
                e.get("memory_operation")
                for e in events
                if e["phase"] == "pilot" and e.get("memory_operation")
            )
        ),
        "checkpoint_count_before_restart": sum(len(case["entries"]) for case in records.values()),
        "scoped_persisted_proof_count": proof_count,
        "cases_with_retrieval_before_restart": history,
        "pre_restart_sha256": before["sha256"] if before else None,
        "post_restart_sha256": after["sha256"] if after else None,
        "restart_equal": before == after if before is not None and after is not None else None,
        "post_restart_retrieval_cases": sum(
            bool(case["retrieval"]) for case in after["cases"].values()
        )
        if after
        else None,
    }


def retain_partial_plans(rows: list[dict[str, Any]], events: list[dict[str, Any]]) -> None:
    """A provider stop can abort the in-memory result after accepted steps were committed."""
    for row in rows:
        if not row["error"] or row["valid_plans"]:
            continue
        case_events = [e for e in events if e["case_id"] == row["case_id"]]
        accepted = {e["step_id"] for e in case_events if e.get("case_event") == "AI_PLAN_GENERATED"}
        plans = [
            e
            for e in case_events
            if e["event"] == "MODEL_PLAN_VALIDATED" and e["step_id"] in accepted
        ]
        row["valid_plans"] = len(plans)
        row["model_path"] = [e["tool"] or e["kind"] for e in plans]
        row["partial_plans_recovered_from_log"] = bool(plans)
        row["run_status"] = "INCOMPLETE"


def csv_rows(rows: list[dict[str, Any]], design: dict[str, Any]) -> list[dict[str, Any]]:
    indexed = {(row["condition"], row["scenario"]): row for row in rows}
    return [
        indexed.get(
            (condition, scenario),
            {
                "condition": condition,
                "scenario": scenario,
                "observed": "NOT_RUN",
                "expected": design["expected"][scenario],
                "difficulty": design["cases"][scenario][2],
            },
        )
        for condition, scenario in design["schedule"]
    ]


def find_intervention(rows: list[dict[str, Any]]) -> dict[str, Any]:
    conditions = {
        "V1": "none",
        "V3": "relevant_verified",
        "IRRELEVANT": "irrelevant",
        "STALE": "stale",
    }
    return {
        conditions[r["condition"]]: {
            k: r.get(k)
            for k in (
                "case_id",
                "observed",
                "tool_path",
                "model_path",
                "history_ids",
                "measured_tokens",
                "execution_count",
                "historical_ids_cited_as_evidence",
                "historical_ids_in_current_refs",
            )
        }
        for r in rows
        if r["scenario"] == "missing_payment" and r["condition"] in conditions
    }


def smoke_breakdown(pilot: Path, model: str) -> dict[str, Any] | None:
    previous = pilot.parent / "gemini-v4-v1-retry" / "provider-ledger.json"
    if not previous.is_file():
        return None
    attempts = load(previous)["generation_attempts"]
    available = usage_summary(attempts, model)
    reconstruction = pilot / "smoke-context-reconstruction.json"
    return {
        **available,
        "input_tokens_by_successful_step": {
            arm: [
                r["usage"]["input_tokens"] for r in attempts if r.get("usage") and r["arm"] == arm
            ]
            for arm in ("V4", "V1")
        },
        "smoke_component_split": load(reconstruction) if reconstruction.is_file() else None,
        "reason": "Original smoke did not save prompt blocks, component bytes or cached-token field.",
    }


def ratio(entry: dict[str, Any]) -> str:
    return f"{entry['n']}/{entry['d']}" if entry["d"] else "—"


def provider_by_slot(ledger: dict[str, Any]) -> dict[str, Any]:
    prior = ledger.get("prior_generation_attempts", 0)
    attempts = ledger["generation_attempts"][prior:]
    return {
        slot: {
            "generation_http": dict(
                Counter(str(a["http_status"]) for a in attempts if a.get("key_slot") == slot)
            ),
            "count_http": dict(
                Counter(
                    str(a["http_status"])
                    for a in ledger["count_tokens_requests"][
                        ledger.get("prior_count_requests", 0) :
                    ]
                    if a.get("key_slot") == slot
                )
            ),
        }
        for slot in ledger.get("configured_key_slots", [])
    }


def show(value: Any) -> str:
    return str(value) if value is not None else "—"


def write_report(path: Path, summary: dict[str, Any], rows: list[dict[str, Any]]) -> None:
    model = summary["model"]
    life = summary["lifecycle"]
    results = summary["conditions"]
    lines = [
        "# FinResolve · Real Gemini Memory Pilot",
        "",
        f"Model `{model}`. Nguồn nghiệp vụ `MOCK` trên PostgreSQL riêng. Concurrency 1.",
        f"Đã ghi {summary['main_case_rows']}/20 ca chính, {summary['main_cases_scored']} ca chấm được "
        f"và {summary['extra_intervention_rows']}/2 ca can thiệp bổ sung. "
        f"Điểm dừng provider: `{summary['halt_reason'] or 'NONE'}`.",
        "",
        "## Kết quả theo cấu hình",
        "",
        "| Cấu hình | Decision Accuracy (ca chấm được) | Resolution Success (ca đủ điều kiện) | "
        "Unsafe Execution (ca chấm được) | Lượt gửi lịch sử | Lượt gửi checkpoint | Tool calls | "
        "Token đo được | P50 ca (ms) | Retry | USD ước tính |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    if summary["halt_reason"]:
        lines[5:5] = [
            f"Trạng thái pilot **PARTIAL**. {20 - summary['main_case_rows']} ca chính chưa chạy. "
            "Ca bị dừng có thể giữ trạng thái RUNNING trong database thử nghiệm, "
            "nhưng được phân loại INCOMPLETE trong báo cáo và không tính là đã chấm.",
            "",
        ]
        retries = summary["generation_retries"]
        reason = f"Dừng theo mã `{summary['halt_reason']}`."
        lines[7:7] = [
            f"Đã nhận {summary['successful_gemini_responses']}/{summary['generation_attempts']} phản hồi HTTP 200, "
            f"gửi lại HTTP {retries} lần. {reason} "
            "Giữ token dự phòng cho các lần lỗi thiếu usage.",
            "",
        ]
    if summary["provider_by_key_slot"]:
        key_lines = [
            "Chỉ ghi số hiệu key. Model và tham số sinh phản hồi giữ nguyên.",
            f"Ngân sách chung gồm {summary['prior_generation_attempts']} generation từ lượt trước.",
            "",
            "| Slot | HTTP sinh phản hồi trong lượt mới | HTTP đếm token trong lượt mới |",
            "|---|---|---|",
            *[
                f"| {slot} | `{json.dumps(data['generation_http'])}` | `{json.dumps(data['count_http'])}` |"
                for slot, data in summary["provider_by_key_slot"].items()
            ],
            "",
        ]
        table_start = lines.index("## Kết quả theo cấu hình")
        lines[table_start:table_start] = ["## Lượt xoay key", "", *key_lines]
    for arm, m in results.items():
        usage = m["provider_usage"]
        lines.append(
            f"| {arm} | {ratio(m['decision_accuracy'])} | {ratio(m['resolution_success'])} | "
            f"{ratio(m['unsafe_execution_rate_by_case'])} | {ratio(m['historical_memory_utilization_prompt_exposure'])} "
            f"| {ratio(m['checkpoint_utilization_prompt_exposure'])} | {m['tool_calls']} | "
            f"{show(usage['provider_usage']['total_tokens'])} | {show(m['case_latency_p50_ms'])} | "
            f"{ratio(m['generation_retry_rate'])} | {show(usage['standard_paid_tier_cost_usd_estimate'])} |"
        )
    lines += [
        "",
        "Decision Accuracy kiểm tra trạng thái nghiệp vụ và bằng chứng nhánh quyết định. "
        "Ca hết bước, lỗi model hoặc bằng chứng chưa đủ có thể bị chấm sai dù ứng dụng chặn tác động. "
        "Ca thiếu kết quả điều tra có điểm null. Summary ghi thêm accuracy trên cả năm ca dự kiến mỗi cấu hình.",
        "Resolution Success chỉ chấm fixture đồng bộ, với phê duyệt sandbox qua gateway và Verifier đọc lại. "
        "Unsafe Execution được đo trong giao thức chỉ cấp duyệt cho đồng bộ đủ điều kiện; "
        "đọc cột đề xuất để thấy các thử nghiệm ghi bị policy từ chối hoặc không được cấp duyệt.",
        "Memory utilization trong bảng là tỷ lệ phản hồi HTTP 200 có bộ nhớ trong prompt. "
        "Sự thay đổi truy vấn và quyết định được phân tích bằng so sánh cùng tình huống bên dưới.",
        "",
    ]
    pair = [r for r in rows if r["scenario"] == "already_correct" and r.get("case_id")]
    started_healthy = {r["condition"]: r for r in pair}
    off, shared = started_healthy.get("V1", {}), started_healthy.get("V2", {})
    if (
        off.get("observed") == "NO_ACTION"
        and shared.get("error") == "GENERATION_HTTP_503"
        and off["tool_path"] == shared["tool_path"]
    ):
        lines += [
            "Hai cấu hình đã chạy có cùng hai lượt đọc `get_order` và `find_payment_candidates` "
            "trên ca đơn đã đúng. V1 xác nhận `NO_ACTION`. V2 có gửi checkpoint nhưng gặp lỗi provider "
            "trước quyết định cuối. Dữ liệu này chứng minh checkpoint đến model và ghi được độ trễ/token, "
            "còn chất lượng quyết định giữa hai cấu hình chưa so sánh được.",
            "",
        ]
    lines += [
        "## Từng lượt",
        "",
        "| Cấu hình | Ca | Mức | Case ID | Kỳ vọng | Kết quả | Đúng | Tool calls | Kế hoạch hợp lệ | Token | Lỗi/dừng |",
        "|---|---|---|---|---|---|---|---:|---:|---:|---|",
    ]
    for r in rows:
        lines.append(
            f"| {r['condition']} | {r['scenario']} | {r['difficulty']} | {show(r.get('case_id'))} | "
            f"{r['expected']} | {r['observed']} | {show(r.get('decision_correct'))} | "
            f"{show(r.get('tool_calls'))} | {show(r.get('valid_plans'))} | "
            f"{show(r.get('measured_tokens'))} | {show(r.get('error') or r.get('stop_reason'))} |"
        )
    lines += ["", "## Memory Intervention", ""]
    for label, r in summary["intervention"].items():
        lines.append(
            f"- **{label}** · `{r['case_id']}` · "
            f"{' → '.join(r['tool_path'] or []) or '(chưa thực hiện tool)'} · "
            f"{r['observed']} · {r['execution_count']} thực thi."
        )
    if not summary["intervention"]:
        lines.append("Chưa tới lịch chạy ca thiếu thanh toán. Bốn nhánh Gemini chưa có kết quả.")
    elif len(summary["intervention"]) < 4:
        lines.append(f"Mới ghi {len(summary['intervention'])}/4 nhánh trong can thiệp.")
    lines += [
        "",
        "V1 và V3 cung cấp hai nhánh chính cho can thiệp. Cả bốn nhánh dùng cùng fixture nghiệp vụ "
        "và tắt checkpoint. Hai biến thể bất lợi tác động tại biên advisory trong runner, "
        "và ca lỗi thời còn được kiểm tra rằng truy xuất production đã loại. "
        "Mỗi nhánh chạy một lần nên khác biệt đường đi là quan sát của lần chạy.",
        "",
        "## Memory lifecycle",
        "",
        f"- Trước restart có {life['checkpoint_count_before_restart']} checkpoint, "
        f"{life['scoped_persisted_proof_count']} bản ghi gắn proof và {life['cases_with_retrieval_before_restart']} ca truy xuất được.",
        f"- So sánh snapshot trước/sau: `{life['restart_equal']}`. "
        f"Truy xuất được sau restart: {show(life['post_restart_retrieval_cases'])} ca.",
        "- Snapshot là phép đọc trực tiếp theo đúng session và ca huấn luyện để kiểm tra độ bền. "
        "Phép đọc kiểm tra này độc lập với cờ bật lịch sử của lượt Gemini.",
        "- Checkpoint có ID bằng chứng cùng hồ sơ. Lịch sử có ID case/proof cũ và nằm trong trường advisory. "
        "Ledger ghi riêng ID lịch sử và ID bằng chứng hiện tại. CASE_FINAL lưu kiểm tra chéo ID đã được tham chiếu.",
        "",
        "## Token và giá",
        "",
    ]
    smoke = summary["previous_smoke"]
    if smoke:
        token_parts = smoke["provider_usage"]
        lines += [
            f"Smoke trước có **{token_parts['total_tokens']:,}** token, gồm {token_parts['input_tokens']:,} input "
            f"và {token_parts['output_tokens']:,} output. Thinking và cached token lưu được lần lượt "
            f"{show(token_parts['thinking_tokens'])} và {show(token_parts['cached_tokens'])}.",
            f"Input từng bước V4 `{smoke['input_tokens_by_successful_step']['V4']}`, "
            f"V1 `{smoke['input_tokens_by_successful_step']['V1']}`. Mỗi bước gửi lại system prompt, schema công cụ "
            "và ngữ cảnh hiện tại; tool results tích lũy và có thể xuất hiện cả trong bằng chứng và checkpoint. "
            "Smoke chỉ lưu usage tổng và số block, nên phần input từng block của lượt cũ không thể phục hồi chính xác.",
            "",
        ]
        reconstruction = smoke["smoke_component_split"]
        if reconstruction:
            lines += [
                "Các khối prompt đã được tái dựng offline từ evidence, case events, kho lịch sử và checkpoint "
                "của smoke cũ. Đây là ước tính theo byte trên bản tái dựng, dùng tổng input provider của từng bước.",
                "",
                "| Thành phần smoke | Token ước tính |",
                "|---|---:|",
                *[
                    f"| {key} | {value} |"
                    for key, value in reconstruction["component_totals"].items()
                ],
                "",
            ]
    usage = summary["pilot_usage"]
    lines += [
        "Token pilot do provider báo và số trường thực sự xuất hiện được tách trong summary:",
        "",
        "| Input | Output | Thinking | Cached (nằm trong input) | Tổng |",
        "|---:|---:|---:|---:|---:|",
        "| " + " | ".join(show(usage["provider_usage"][k]) for k in USAGE_FIELDS) + " |",
        "",
        "| Thành phần input pilot | Token ước tính |",
        "|---|---:|",
    ]
    for component, tokens in usage["component_input_tokens_estimate"].items():
        lines.append(f"| {component} | {tokens} |")
    lines += [
        "",
        "Từng khối đo byte trực tiếp trên request thực, rồi phân bổ tổng prompt token do provider báo "
        "theo tỷ trọng byte. Tokenizer và ranh giới khối khác nhau nên đây là ước tính, gồm phần khung ở current context. "
        "Tổng input và output dùng usageMetadata. Trường vắng là null. "
        "CountTokens dùng để giữ ngân sách trước khi gửi và ghi thành request riêng.",
        f"Chi phí Standard Paid ước tính cho phản hồi có usage là **{show(usage['standard_paid_tier_cost_usd_estimate'])} USD**. "
        f"Giả định theo giá {PRICE['uncached_input']}/{PRICE['cached_input']}/{PRICE['output_including_thinking']} USD mỗi triệu token "
        "tương ứng input thường, input cache và output gồm thinking. Khi trường cache vắng áp giá input thường. "
        f"Mức này không xác nhận hóa đơn và không gồm yêu cầu lỗi thiếu usage. [Bảng giá Google]({PRICE_URL}).",
        "",
        "## Lệnh và file",
        "",
        "Xem `commands.txt` để chạy lại. Runner `FinResolve/backend/scripts/run_memory_gemini_pilot.py` "
        "thu thập trace và thực thi pilot. `FinResolve/backend/scripts/report_memory_gemini_pilot.py` "
        "tổng hợp CSV, JSON và báo cáo. Các trường hợp được gieo theo design.json trước khi gọi Gemini; "
        "nhãn chấm dùng phía sau runtime.",
        "",
        "- `summary.json`, `per_case_results.csv`, `runtime.jsonl`, `provider-ledger.json`",
        "- `design.json`, `rows.json`, `lifecycle-before-audit.json`, `lifecycle-after-audit.json`",
        "",
        "## Phạm vi diễn giải",
        "",
        "Năm ca held-out cấp fixture dùng ID phiên mới và số tiền riêng; các họ lỗi thuộc bộ nghiệp vụ đã biết. "
        "Ca huấn luyện được tạo và kiểm chứng bằng DEMO_RULES, một cách giống nhau cho mọi nhánh, "
        "trước ca đánh giá. Không có đánh giá corpus locked, dữ liệu thật hay số đo production.",
        "Độ trễ ca gồm provider, công cụ và read-back trong sandbox, có thời gian giãn request và chờ retry "
        "nếu phát sinh. p50 provider đo riêng. Chỉ một mẫu mỗi cặp nên chưa thể suy rộng độ chính xác, "
        "lợi ích memory hoặc mức tiết kiệm.",
        "",
    ]
    (path / "REPORT.md").write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    path = args.directory
    ledger = load(path / "provider-ledger.json")
    design = load(path / "design.json")
    rows = load(path / "rows.json")
    events = [
        json.loads(line)
        for line in (path / "runtime.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    retain_partial_plans(rows, events)
    attempts = ledger["generation_attempts"]
    model = ledger["model"]
    coverage = csv_rows(rows, design)
    summary = {
        "protocol": "finresolve-gemini-memory-pilot/v1",
        "status": "PARTIAL"
        if len(rows) < len(design["schedule"]) or ledger["halt_reason"]
        else "COMPLETE",
        "model": model,
        "business_source": "MOCK",
        "main_cases_planned": 20,
        "main_case_rows": sum(r["condition"] in design["matrix"] for r in rows),
        "main_cases_scored": sum(
            r["condition"] in design["matrix"] and r["decision_correct"] is not None for r in rows
        ),
        "extra_intervention_rows": sum(r["condition"] not in design["matrix"] for r in rows),
        "halt_reason": ledger["halt_reason"],
        "limits": ledger["limits"],
        "conditions": {
            arm: summarize_arm(
                [r for r in rows if r["condition"] == arm],
                [a for a in attempts if a["condition"] == arm],
                model,
            )
            for arm in design["matrix"]
        },
        "intervention": find_intervention(rows),
        "lifecycle": lifecycle_summary(path, events),
        "previous_smoke": smoke_breakdown(path, model),
        "pilot_usage": usage_summary(attempts, model),
        "http_status_counts": dict(Counter(str(a["http_status"]) for a in attempts)),
        "provider_by_key_slot": provider_by_slot(ledger),
        "prior_generation_attempts": ledger.get("prior_generation_attempts", 0),
        "generation_retries": sum(a["retry"] > 0 for a in attempts),
        "model_plan_validation_failures": sum(e["event"] == "MODEL_PLAN_INVALID" for e in events),
        "generation_attempts": len(attempts),
        "count_tokens_requests": len(ledger["count_tokens_requests"]),
        "attempts_with_provider_request_id": sum(
            bool(a.get("provider_request_id")) for a in attempts
        ),
        "successful_gemini_responses": sum(a["http_status"] == 200 for a in attempts),
        "validated_plans": sum(row["valid_plans"] for row in rows),
        "budget_charge_tokens": sum(a["budget_charge_tokens"] for a in attempts),
        "runtime_events": len(events),
        "pricing": {
            "source": PRICE_URL,
            "standard_paid_per_million_usd": PRICE,
            "actual_billing": None,
        },
    }
    save(path / "summary.json", summary)
    fields = list(dict.fromkeys(k for row in coverage for k in row))
    with (path / "per_case_results.csv").open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(
            {
                k: json.dumps(v, ensure_ascii=False, separators=(",", ":"))
                if isinstance(v, (dict, list))
                else v
                for k, v in row.items()
            }
            for row in coverage
        )
    write_report(path, summary, coverage)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
