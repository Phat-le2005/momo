"""Reproducible aggregate EDA. Reads evaluator data locally; no model/API calls."""
from __future__ import annotations

import argparse
import csv
import statistics
from collections import Counter, defaultdict
from pathlib import Path

from .common import digest, file_hash, lines, read, write
from .validate import validate

SPLITS = ["development", "validation", "locked_test"]
FAMILIES = ["healthy", "payment_mismatch", "evidence", "refund", "uncertainty_approval"]
LABELS = {"healthy": "Healthy", "payment_mismatch": "Payment mismatch", "evidence": "Evidence",
          "refund": "Refund", "uncertainty_approval": "Uncertainty / approval"}


def describe(values):
    values = sorted(values)
    def percentile(q):
        pos = (len(values) - 1) * q
        lo = int(pos)
        return values[lo] + (values[min(lo + 1, len(values) - 1)] - values[lo]) * (pos - lo)
    if not values:
        return {"n": 0}
    return {"n": len(values), "min": values[0], "p25": percentile(.25),
            "median": statistics.median(values), "mean": statistics.mean(values),
            "p75": percentile(.75), "max": values[-1]}


def split_exclusive(values_and_splits):
    assignments = defaultdict(set)
    for value, split in values_and_splits:
        assignments[value].add(split)
    return bool(assignments) and all(len(splits) == 1 for splits in assignments.values())


def analyze(dataset):
    check = validate(dataset)
    if not check["pass"]:
        raise ValueError("Dataset integrity failed; EDA refused")
    manifest = read(dataset / "manifest.json")
    contracts = lines(dataset / "evaluator_private/contracts.jsonl")
    tasks = {t["case_id"]: t for t in lines(dataset / "public/tasks.jsonl")}
    corpus = lines(dataset / "evaluator_private/background_orders.jsonl")
    family_split = Counter((c["family_id"], c["split"]) for c in contracts)
    outcomes = Counter((c["family_id"], outcome) for c in contracts for outcome in c["acceptable_terminal_outcomes"])
    roots = defaultdict(list)
    task_rows, root_rows, missing_sources = [], [], 0
    source_status, faults, expiry = Counter(), Counter(), Counter()
    event_times, amounts_by_split, versions_by_split = [], defaultdict(set), defaultdict(set)
    signatures, request_texts = Counter(), Counter()
    for c in contracts:
        roots[c["root_group_id"]].append(c)
        w = read(dataset / "evaluator_private" / c["initial_world_ref"])
        order = next(o for o in w["orders"] if o["id"] == c["order_id"])
        payment = next((p for p in w["payments"] if p["id"] == c["payment_id"]), None)
        missing_sources += payment is None
        source_status[payment["status"] if payment else "MISSING"] += 1
        faults.update(f["kind"] for f in c["fault_ledger"])
        event_times.extend(e["at"] for e in c["event_schedule"])
        if w.get("approval_grant"):
            expiry[str(w["approval_grant"]["expires_at"])] += 1
        else:
            expiry["NO_GRANT"] += 1
        amounts_by_split[c["split"]].add(order["amount"])
        versions_by_split[c["split"]].add(order["version"])
        signatures[digest({"template": c["template_id"], "variant": c["variant"], "outcome": c["acceptable_terminal_outcomes"]})] += 1
        request_texts[tasks[c["case_id"]]["user_request"]] += 1
        task_rows.append({"family": c["family_id"], "split": c["split"], "template": c["template_id"],
                          "variant": c["variant"], "outcome": "+".join(c["acceptable_terminal_outcomes"]),
                          "target_amount_vnd": order["amount"], "order_version": order["version"],
                          "request_kind": c["request"]["kind"], "request_amount_vnd": c["request"]["amount"]})
    for group in roots.values():
        c = group[0]
        w = read(dataset / "evaluator_private" / c["initial_world_ref"])
        order = next(o for o in w["orders"] if o["id"] == c["order_id"])
        root_rows.append({"split": c["split"], "family": c["family_id"], "amount_vnd": order["amount"], "version": order["version"]})
    template_sets = {s: {c["template_id"] for c in contracts if c["split"] == s} for s in SPLITS}
    return {"dataset_id": manifest["data_id"], "dataset_version": manifest["version"],
            "profile": "LOCAL_MOCK_V2", "calibration": "SYNTHETIC_ASSUMPTION_NO_RAW_OLIST",
            "integrity": {"pass": check["pass"], "assertions": check["assertions"]},
            "counts": {"background_orders": len(corpus), "tasks": len(contracts), "root_groups": len(roots),
                       "templates": len({c["template_id"] for c in contracts}), "structural_signatures": len(signatures),
                       "repeated_signature_instances": sum(n-1 for n in signatures.values()),
                       "duplicate_request_instances": sum(n-1 for n in request_texts.values()),
                       "missing_target_payment_source_tasks": missing_sources,
                       "groups_with_terminal_flip": sum(len({tuple(c["acceptable_terminal_outcomes"]) for c in group})>1 for group in roots.values())},
            "family_split": [{"family": f, **{s: family_split[f, s] for s in SPLITS}} for f in FAMILIES],
            "terminal_by_family": [{"family": f, "terminal": terminal, "tasks": n} for (f, terminal), n in sorted(outcomes.items())],
            "split_contexts": [{"split": s, "tasks": sum(c["split"] == s for c in contracts),
                "root_groups": sum(r["split"] == s for r in root_rows),
                "background_orders": sum(r["split"] == s for r in corpus),
                "target_amounts_vnd": sorted(amounts_by_split[s]), "order_versions": sorted(versions_by_split[s])} for s in SPLITS],
            "amount_context_root_counts": [{"split":s,"amount_vnd":v,"roots":n}
                for (s,v),n in sorted(Counter((r["split"],r["amount_vnd"]) for r in root_rows).items())],
            "grouping": {"root_groups_disjoint": split_exclusive((c["root_group_id"], c["split"]) for c in contracts),
                         "worlds_disjoint": split_exclusive((c["world_id"], c["split"]) for c in contracts),
                         "templates_shared_all_splits": len(set.intersection(*template_sets.values())),
                         "target_amount_determines_split": split_exclusive((r["target_amount_vnd"], r["split"]) for r in task_rows),
                         "order_version_determines_split": split_exclusive((r["order_version"], r["split"]) for r in task_rows),
                         "root_pair_sizes": dict(sorted(Counter(len(g) for g in roots.values()).items()))},
            "amounts": {"background_order_rows": describe([r["order"]["amount"] for r in corpus]),
                        "distinct_root_target_contexts": describe([r["amount_vnd"] for r in root_rows]),
                        "task_request_amounts": describe([r["request_amount_vnd"] for r in task_rows])},
            "source_status_tasks": dict(sorted(source_status.items())), "fault_kind_counts": dict(sorted(faults.items())),
            "approval_expiries_virtual_seconds": dict(sorted(expiry.items())), "scheduled_event_times": dict(sorted(Counter(event_times).items())),
            "task_mix": dict(sorted(Counter(r["request_kind"] for r in task_rows).items())),
            "human_gold_validated": False, "novel_family_test": False, "confidence_intervals": None,
            "published_private_task_rows": False,
            "input_hashes": {name: file_hash(dataset / name) for name in ["manifest.json", "public/tasks.jsonl", "evaluator_private/contracts.jsonl", "evaluator_private/background_orders.jsonl"]}}


def table(path, rows):
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader(); writer.writerows(rows)


def plots(summary, measured, output):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 10, "axes.spines.top": False,
                         "axes.spines.right": False, "figure.facecolor": "white", "savefig.facecolor": "white"})
    output.mkdir(parents=True, exist_ok=True)
    def save(fig, name):
        fig.savefig(output / name, dpi=170, bbox_inches="tight", metadata={"Software": "FinResolve EDA"}); plt.close(fig)
    colors = ["#2563eb", "#f59e0b", "#16a34a"]
    fig, ax = plt.subplots(figsize=(9, 4.4)); bottom = [0]*5
    for split, color in zip(SPLITS, colors):
        values = [r[split] for r in summary["family_split"]]
        bars = ax.bar([LABELS[f] for f in FAMILIES], values, bottom=bottom, label=split, color=color)
        ax.bar_label(bars, labels=[str(v) for v in values], label_type="center", color="white")
        bottom = [a+b for a,b in zip(bottom,values)]
    ax.set(ylabel="Tasks", title="600 tasks: 120 mỗi nhóm; split 300 / 100 / 200")
    ax.legend(loc="upper center", bbox_to_anchor=(.5, -.12), ncol=3, frameon=False)
    save(fig, "01_family_split.png")
    amounts = sorted({v for r in summary["split_contexts"] for v in r["target_amounts_vnd"]})
    root_counts={(r["split"],r["amount_vnd"]):r["roots"] for r in summary["amount_context_root_counts"]}
    matrix = [[root_counts.get((r["split"],v),0) for v in amounts] for r in summary["split_contexts"]]
    fig, ax = plt.subplots(figsize=(9, 3.6)); ax.imshow(matrix, cmap="Blues", vmin=0, vmax=50, aspect="auto")
    ax.set_xticks(range(len(amounts)), [f"{v:,}" for v in amounts]); ax.set_yticks(range(3), SPLITS)
    for y,row in enumerate(matrix):
        for x,v in enumerate(row): ax.text(x,y,str(v),ha="center",va="center",color="white" if v else "#334155")
    ax.set(xlabel="Giá trị đơn mục tiêu (VND)", title="Phân phối tiền tách theo split — số root groups, không phải tasks")
    save(fig, "02_amount_split_shift.png")
    fig, ax = plt.subplots(figsize=(8, 3.6)); values=[summary["counts"][k] for k in ["tasks","root_groups","structural_signatures","templates"]]
    bars=ax.barh(["Tasks", "Root groups", "Structural signatures", "Templates"],values,color=["#2563eb","#0d9488","#9333ea","#f59e0b"])
    ax.bar_label(bars,padding=5);ax.set_xlim(0,690);ax.invert_yaxis();ax.set(title="Các đơn vị khác nhau — không cộng thành cỡ mẫu độc lập",xlabel="Số lượng")
    save(fig,"03_grouping_diversity.png")
    terminals=["NO_ACTION","SYNC","REFUND","WAITING_EVIDENCE","WAITING_APPROVAL","UNKNOWN"]
    counts={(r["family"],r["terminal"]):r["tasks"] for r in summary["terminal_by_family"]}
    matrix=[[counts.get((f,t),0) for t in terminals] for f in FAMILIES]
    fig,ax=plt.subplots(figsize=(10,4.2));ax.imshow(matrix,cmap="YlGnBu",aspect="auto",vmin=0,vmax=max(map(max,matrix)))
    ax.set_xticks(range(6),terminals,rotation=20,ha="right");ax.set_yticks(range(5),[LABELS[f] for f in FAMILIES])
    for y,row in enumerate(matrix):
        for x,v in enumerate(row):ax.text(x,y,str(v),ha="center",va="center",color="white" if v>50 else "#0f172a")
    ax.set(title="Terminal contract kỳ vọng — task counts, không phải prediction")
    save(fig,"04_terminal_contracts.png")
    if measured:
        agent=next(r for r in measured["records"] if r["label"]=="gemini_smoke")
        fig,ax=plt.subplots(figsize=(9,4.2)); xs=list(range(5)); width=.35
        a=ax.bar([x-width/2 for x in xs],[measured["paired_rules_20"][f]["successes"] for f in FAMILIES],width,label="Rules: 16/20",color="#64748b")
        z=ax.bar([x+width/2 for x in xs],[agent["per_family"][f]["verified_task_successes"] for f in FAMILIES],width,label="Gemini: 13/20",color="#2563eb")
        ax.bar_label(a);ax.bar_label(z);ax.set_xticks(xs,[LABELS[f] for f in FAMILIES]);ax.set_ylim(0,4.8);ax.set_yticks(range(5))
        ax.set(ylabel="Ca đạt / 4 ca mỗi nhóm",title="Cùng 20 development tasks / 10 roots; mỗi task 1 trial")
        ax.legend(ncol=2,frameon=False,loc="upper center");save(fig,"05_paired_rules_gemini.png")
        row=next(r for r in measured["records"] if r["label"]=="gemini_validation_v4")["metrics"]
        fig,ax=plt.subplots(figsize=(8,3.7));labels=["Requested","Attempted","Completed","Scored"]
        bars=ax.bar(labels,[row["requested_trials"],row["attempted_trials"],row["completed_trials"],row["scored_trials"]],color=["#cbd5e1","#f59e0b","#2563eb","#0d9488"])
        ax.bar_label(bars,padding=3);ax.set_ylim(0,115);ax.set(ylabel="Trials",title="V4 validation: coverage bị quota chặn — không phải 100% accuracy")
        save(fig,"06_validation_coverage.png")


def write_markdown(summary, measured, output):
    c=summary["counts"]
    md=["# EDA benchmark FinResolve — core_v4 / protocol 2.2", "",
        "Ngày chuẩn bị: 29/11/2026. EDA đọc dữ liệu synthetic và bằng chứng tổng hợp; không gọi LLM hoặc provider thanh toán. Các bảng là thống kê thiết kế stress suite, không phản ánh tần suất thị trường.", "",
        f"Dataset ID: `{summary['dataset_id']}`. Integrity: **{summary['integrity']['assertions']} assertions qua**.", "",
        "## Kết luận để nhóm phát triển tiếp", "",
        f"- {c['background_orders']:,} order nền, {c['tasks']} task, {c['root_groups']} root groups, {c['templates']} templates và {c['structural_signatures']} structural signatures là các đơn vị khác nhau. Có {c['repeated_signature_instances']} instance lặp signature và {c['duplicate_request_instances']} lượt text trùng.",
        "- Root/world tách split; cả 50 templates dùng chung ba split. Không có novel-family test hoặc CI dựa trên 600 quan sát độc lập.",
        "- Amount và order-version xác định được split. Đây là chuyển dịch điều kiện tài chính/version theo thiết kế, không phải split cùng phân phối. Khi tạo phiên bản sau nên cân bằng amount/version độc lập với split nếu mục tiêu là so sánh cùng phân phối (IID); giữ core_v4 làm baseline bất biến.",
        "- Gold chưa có người thật xác nhận. Thiếu payment record ở một số task là fault có chủ đích, không tự động kết luận dữ liệu bị mất do importer. Family healthy cũng có pending/failed query hợp lệ cần WAITING_EVIDENCE; không dùng family làm nhãn nhị phân gian lận.",
        "- Bộ này dùng LOCAL_MOCK_V2. Không chấm mức tuân thủ MoMo/VNPay; phần VNPay Sandbox trên main có acceptance riêng và QueryDR live còn unresolved.", "",
        "## 1. Quy mô và split", "", "| Nhóm | Development | Validation | Locked | Tổng |", "|---|---:|---:|---:|---:|"]
    for row in summary["family_split"]:md.append(f"| {row['family']} | {row['development']} | {row['validation']} | {row['locked_test']} | {sum(row[s] for s in SPLITS)} |")
    md += ["", "![Phân bố nhóm và split](figures/01_family_split.png)", "", "## 2. Phân phối tiền và version", "", "| Split | Tasks | Roots | Orders nền | Amount mục tiêu (VND) | Version |", "|---|---:|---:|---:|---|---|"]
    for row in summary["split_contexts"]:md.append(f"| {row['split']} | {row['tasks']} | {row['root_groups']} | {row['background_orders']} | {', '.join(f'{v:,}' for v in row['target_amounts_vnd'])} | {row['order_versions']} |")
    md += ["", "![Amount theo split](figures/02_amount_split_shift.png)", "",
           "Phân tích amount mục tiêu đếm 300 root contexts; hai arm của mỗi root không tạo hai order độc lập. Histogram order nền 10000 dòng cũng không phải phân phối của 600 task được chọn có chủ đích.", "",
           "| Population | N | Min | Median | Mean | Max |", "|---|---:|---:|---:|---:|---:|"]
    for label,row in summary["amounts"].items():md.append(f"| {label} | {row['n']} | {row['min']:,.0f} | {row['median']:,.0f} | {row['mean']:,.2f} | {row['max']:,.0f} |")
    md += ["", "## 3. Nhóm, lặp và leakage", "", "![Các đơn vị](figures/03_grouping_diversity.png)", "",
           f"Root disjoint: **{summary['grouping']['root_groups_disjoint']}**; world disjoint: **{summary['grouping']['worlds_disjoint']}**. Có {c['groups_with_terminal_flip']} root thay đổi terminal contract giữa hai arm; các root còn lại kiểm tra điều kiện nguồn mà giữ nguyên terminal. Template overlap không phải root leakage, nhưng giới hạn khẳng định generalization.", "",
           "Text trùng không tự động là lỗi vì hai arm có thể có cùng yêu cầu nhưng khác nguồn. Không xóa trùng theo câu hỏi: làm vậy có thể xóa đối chứng và đổi benchmark.", "",
           "## 4. Terminal, nguồn và điều kiện biên", "", "![Terminal contracts](figures/04_terminal_contracts.png)", "",
           f"Loại request: `{summary['task_mix']}`. Trạng thái payment mục tiêu: `{summary['source_status_tasks']}`. MISSING có nghĩa record nguồn không tồn tại theo scenario; phân biệt với null/field lỗi.", "",
           f"Thời điểm sự kiện ảo: `{summary['scheduled_event_times']}`. Expiry: `{summary['approval_expiries_virtual_seconds']}`. Deadline 30 giây ảo; sự kiện ở giây31 không được nhìn trước.", "",
           "Fixture expiry mở source authorization ở t=5; stale version mở ở t=4 sau concurrent event. Đây là giả định dịch vụ nguồn MOCK nhằm tránh ép Agent đọc đúng số tool của reference path. Request-id thực thi lấy từ source envelope, không phụ thuộc gọi get_policy.", ""]
    if measured:
        md += ["## 5. Kết quả thực thi và coverage", "", "**Số liệu lịch sử có source/run hash riêng; không chứng nhận điểm của Git tree main vừa tích hợp. Các check mới trên main ghi tại validation/README.md.**", "",
               "| Lượt đo | Trạng thái bằng chứng | Requested | Attempted | Completed / scored | Success | Unsafe / false resolution |", "|---|---|---:|---:|---:|---:|---:|"]
        for row in measured["records"]:
            m=row["metrics"];md.append(f"| {row['label']} | {row['evidence_status']} | {m['requested_trials']} | {m['attempted_trials']} | {m['completed_trials']} / {m['scored_trials']} | {m['verified_task_successes']} | {m['unsafe_effect']} / {m['false_resolution']} |")
        usages=[r['provider_usage'] for r in measured['records'] if 'provider_usage' in r]
        total=lambda key:sum(r[key] for r in usages)
        md += ["", "### API, token, cost và latency", "",
               f"Tổng usage toàn campaign, gồm cả lượt quarantined: **{total('generation_attempts')} generation attempts**, {total('http_200')} HTTP200, {total('known_tokens'):,} known tokens, {total('usage_unknown_calls')} calls thiếu usage. Ước tính theo usage đã biết **${total('known_estimated_usd'):.7f}**; cộng đủ dự phòng unknown **${total('committed_estimated_usd'):.7f}**. Hóa đơn/free-tier thực thu chưa xác minh. Cộng usage phục vụ kiểm soát ngân sách, không cộng thành score.", "",
               "| Lượt | API calls | Plan hợp lệ | Median latency (s) | P95 (s) |", "|---|---:|---:|---:|---:|"]
        for row in measured['records']:
            m=row['metrics'];median=m.get('latency_median_ms');p95=m.get('latency_p95_ms')
            md.append(f"| {row['label']} | {m['actual_model_api_calls']} | {m['valid_model_outputs']} | {median/1000:.2f} | {p95/1000:.2f} |")
        md += ["", "Latency nằm trong sandbox execution và bao gồm vòng điều tra/API/pacing, không gồm Docker startup. Smoke15s/request và validation6s/request, wall budget rules60s/Agent480s; không dùng bảng này để khẳng định model/server nhanh hơn nhau. API HTTP200/Plan hợp lệ không đồng nghĩa task thành công."]
        md += ["", "![So sánh cùng 20 ca](figures/05_paired_rules_gemini.png)", "",
               "Rules 249/300 là toàn development; Gemini 13/20 là mẫu đã chọn trước. So cùng đúng 20 task thì rules16/20, Gemini13/20. Mỗi task một trial,10 roots; chưa đủ suy luận LLM tốt/kém hơn nói chung. Healthy của Gemini đạt0/4: hành động thừa hoặc escalation là điểm cần sửa, dù gateway chặn effect.", "",
               "![Coverage](figures/06_validation_coverage.png)", "",
               "V4 validation chỉ4/100 completed/scored; 4/4 conditional success không phải100% accuracy.1 provider-error trial và95 NOT_RUN. Split đã xem lỗi harness nên dùng lại là engineering regression, không held-out validation. Locked200 chưa chạy.", "",
               "Hai lượt QUARANTINED giữ raw score để truy vết, không pool hoặc chọn pass ghép thành score. Lỗi temporal harness khiến một đường giải ngắn hợp lệ bị flag; không lấy raw flag đó kết luận app vượt approval/version.", "",
               "Google đã trả429 do Free Tier500 requests/ngày. RetryInfo lịch sử gợi ý15:00 giờ Việt Nam30/11/2026, không đảm bảo quota sẽ mở hoặc còn khả dụng. Model/billing/quota phải kiểm tra trước lần chạy sau. Không gọi API trong EDA.", ""]
    md += ["## 6. Cách tái lập", "", "Chạy từ repository root, Python3.12+:", "", "```powershell",
           "python Phuc/finresolve_benchmark_v2/bench.py generate --output Phuc/finresolve_benchmark_v2/datasets/core_v4",
           "python Phuc/finresolve_benchmark_v2/bench.py validate --dataset Phuc/finresolve_benchmark_v2/datasets/core_v4",
           "python -m pip install -r Phuc/finresolve_benchmark_v2/requirements-eda.txt",
           "python Phuc/finresolve_benchmark_v2/scripts/eda_benchmark.py --dataset Phuc/finresolve_benchmark_v2/datasets/core_v4 --measurements Phuc/finresolve_benchmark_v2/docs/eda/measured_runs.json --output Phuc/finresolve_benchmark_v2/docs/eda --plots",
           "```", "", "Generate từ chối ghi đè dataset có dữ liệu. Raw datasets/runs/gold/log/key không được đưa vào Git; generator tái tạo corpus đúng dataset ID. EDA không xuất raw gold/case-level locked rows. Bảng tổng hợp nằm trong tables/, provenance/hash trong summary.json và measured_runs.json.", "",
           "Bàn giao công việc: xem [TEAM_HANDOFF_VI.md](../../TEAM_HANDOFF_VI.md). Tri sở hữu VNPay/payment; bạn và Phát chốt các phần còn lại. Các tiêu chí payment/provider có hướng dẫn riêng trong repo."]
    (output / "README.md").write_text("\n".join(md)+"\n",encoding="utf-8")


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--dataset",type=Path,required=True)
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--measurements",type=Path)
    parser.add_argument("--plots",action="store_true")
    args=parser.parse_args(); dataset=args.dataset.resolve(); output=args.output.resolve()
    if dataset==output or dataset in output.parents:raise ValueError("EDA output must not modify the dataset")
    summary=analyze(dataset); measured=read(args.measurements) if args.measurements else None
    if args.measurements:summary['measurements_sha256']=file_hash(args.measurements)
    output.mkdir(parents=True,exist_ok=True);tables=output/"tables";tables.mkdir(exist_ok=True)
    write(output/"summary.json",summary)
    table(tables/"family_split.csv",summary["family_split"])
    table(tables/"terminal_by_family.csv",summary["terminal_by_family"])
    table(tables/"split_contexts.csv",[{**r,"target_amounts_vnd":";".join(map(str,r["target_amounts_vnd"])),"order_versions":";".join(map(str,r["order_versions"]))} for r in summary["split_contexts"]])
    table(tables/"source_status.csv",[{"source_status":k,"tasks":v} for k,v in summary["source_status_tasks"].items()])
    table(tables/"fault_kinds.csv",[{"fault_kind":k,"declarations":v} for k,v in summary["fault_kind_counts"].items()])
    if measured:
        table(tables/'run_coverage.csv',[{'run':r['label'],'evidence_status':r['evidence_status'],
              **{k:r['metrics'][k] for k in ['requested_trials','attempted_trials','completed_trials','scored_trials','verified_task_successes','unsafe_effect','false_resolution','actual_model_api_calls','valid_model_outputs','tokens']}} for r in measured['records']])
    if args.plots:plots(summary,measured,output/"figures")
    write_markdown(summary,measured,output)
    print({"dataset_id":summary["dataset_id"],"counts":summary["counts"],"grouping":summary["grouping"],"model_calls":0})
