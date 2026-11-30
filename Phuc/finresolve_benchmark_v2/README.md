# FinResolve benchmark và EDA

Điểm bắt đầu cho Phát/Tri và nhóm: **[EDA tiếng Việt có 6 biểu đồ](docs/eda/README.md)** → **[bàn giao công việc](TEAM_HANDOFF_VI.md)** → [protocol](EVALUATION_PROTOCOL.md).

Để Phúc review trên giao diện: **[trang review development local](review_ui/README.md)**. Sau khi có corpus, chạy `python Phuc/finresolve_benchmark_v2/review_ui/server.py` từ root repo và mở `http://127.0.0.1:8768`. Trang cho đọc nguồn, đối chiếu contract, lưu nhận xét riêng và chạy một ca Rules; không gọi API Gemini/payment. Có [ghi chú data](../GHI_CHU_DATA_BENCHMARK_CHO_PHUC.md) và [hướng dẫn check từng bước](../HUONG_DAN_CHECK_BENCHMARK_CHO_PHUC.md).

Bản hiện tại: **core_v4 / protocol 2.2**, 10000 orders synthetic, 600 tasks, split development/validation/locked = 300/100/200. Dataset ID tái lập:

```text
9a51edde1fb967a476232ba51f4ea0cb04a06d12d622f41278a8385253d62358
```

Mã generator/evaluator, EDA và bảng thống kê được version-control. Raw data, private gold, raw trials/logs, môi trường Python và key được tạo/lưu riêng và Git ignore. Pull repo rồi generate để có đủ corpus, không cần copy dữ liệu từ máy người khác. EDA chỉ xuất aggregate, không xuất locked case-level gold.

## Chạy nhanh từ repository root

Python 3.12+; generation/validation/unit tests không cần key, API hay Docker:

```powershell
python Phuc/finresolve_benchmark_v2/bench.py generate --output Phuc/finresolve_benchmark_v2/datasets/core_v4
python Phuc/finresolve_benchmark_v2/bench.py validate --dataset Phuc/finresolve_benchmark_v2/datasets/core_v4
python -m unittest discover -s Phuc/finresolve_benchmark_v2/tests -v
```

Generator từ chối ghi đè dataset có dữ liệu. Dùng output mới khi đổi protocol; không sửa label để tăng điểm.

EDA và vẽ lại biểu đồ, không gọi LLM:

```powershell
python -m venv Phuc/finresolve_benchmark_v2/.venv
& Phuc/finresolve_benchmark_v2/.venv/Scripts/python.exe -m pip install -r Phuc/finresolve_benchmark_v2/requirements-eda.txt
& Phuc/finresolve_benchmark_v2/.venv/Scripts/python.exe Phuc/finresolve_benchmark_v2/scripts/eda_benchmark.py --dataset Phuc/finresolve_benchmark_v2/datasets/core_v4 --measurements Phuc/finresolve_benchmark_v2/docs/eda/measured_runs.json --output Phuc/finresolve_benchmark_v2/docs/eda --plots
```

Chỉ cần đọc kết quả thì mở `docs/eda/README.md`; PNG, CSV và JSON đã có sẵn trên GitHub.

## Chạy app runtime với rules

Docker worker dùng app thật trong checkout, DB SQLite tạm và network none; không đọc DB nghiệp vụ. Dependency image có thể build trực tiếp:

```powershell
docker build -t finresolve-api:latest FinResolve/backend
python Phuc/finresolve_benchmark_v2/bench.py run-eval --dataset Phuc/finresolve_benchmark_v2/datasets/core_v4 --mode rules --split development --timeout 60 --output Phuc/finresolve_benchmark_v2/runs/my_rules_development
python Phuc/finresolve_benchmark_v2/bench.py audit-grader --dataset Phuc/finresolve_benchmark_v2/datasets/core_v4 --run Phuc/finresolve_benchmark_v2/runs/my_rules_development --output Phuc/finresolve_benchmark_v2/evidence/my_mutation_audit.json
```

Image cung cấp dependency; mã `backend/app` hiện tại được mount read-only. Vì source mới có hash mới nên run mới không phải phép tái hiện lịch sử theo byte.

## Ablation bộ nhớ trên runtime FinResolve

Dùng runner PostgreSQL của backend để so sánh V1–V4 trên cùng kịch bản sáu bước và ca học riêng. CLI cũng nhận log JSON từ API và worker để tổng hợp số đo. [Cách tạo container QA](../../FinResolve/docs/AGENT_MEMORY.md#log-số-đo-và-benchmark) · [Báo cáo chạy local](../FINRESOLVE_MEMORY_CHECK_REPORT_20261130.md)

```powershell
python Phuc/finresolve_benchmark_v2/bench.py memory-ablation --container finresolve-memory-qa --output Phuc/finresolve_benchmark_v2/validation/local/my-memory-run
python Phuc/finresolve_benchmark_v2/bench.py memory-metrics --log Phuc/finresolve_benchmark_v2/validation/local/my-memory-run/events.jsonl --output Phuc/finresolve_benchmark_v2/validation/local/my-memory-run/all-events-metrics.json
```

Kết quả này dùng DEMO_RULES trên bộ fixture sản phẩm. `run-eval` vẫn là runner của corpus `core_v4`.

## Gemini: opt-in và ngân sách rõ ràng

Copy `.env.example` thành `.env.local` nếu file chưa có, nhập key local; không dán key vào commit, terminal history hoặc báo cáo. API/worker live không tự nhận cấu hình benchmark.

```powershell
python Phuc/finresolve_benchmark_v2/scripts/select_development_smoke.py --dataset Phuc/finresolve_benchmark_v2/datasets/core_v4 --output Phuc/finresolve_benchmark_v2/evidence/development_smoke.json
$ids = ((Get-Content Phuc/finresolve_benchmark_v2/evidence/development_smoke.json -Raw | ConvertFrom-Json).case_ids -join ',')
python Phuc/finresolve_benchmark_v2/bench.py run-eval --dataset Phuc/finresolve_benchmark_v2/datasets/core_v4 --split development --case-list $ids --mode agent --timeout 480 --allow-model-api --max-model-calls 200 --max-tokens 800000 --max-cost 0.75 --input-usd-per-million 0.30 --output-usd-per-million 2.50 --thinking-level minimal --max-output-tokens 2048 --model-timeout 60 --model-interval 15 --provider-retries 2 --output Phuc/finresolve_benchmark_v2/runs/my_gemini_development
```

Model/example prices được đối chiếu ngày 29/11/2026; xác minh lại [Google pricing](https://aistudio.google.com/docs/pricing#gemini-3.5-flash-lite) và [quota](https://aistudio.google.com/docs/rate-limits) trước khi gọi. Không bật billing hoặc thay provider tự động. Mọi generation attempt, retry và unknown reservation đều vào ledger. Resume chỉ dùng cùng code/data/model/config hash và không reset ngân sách.

## Đọc đúng các con số đã đo

- Historical rules development: 249/300. Cùng mẫu 20 ca: rules 16/20, Gemini 13/20, zero unsafe/false-resolution trong smoke hợp lệ.
- V4 validation: requested100 / attempted5 / completed-scored4 / provider-error1 / NOT_RUN95 do quota ngày Free Tier500. Không coi 4/4 là100% accuracy; locked200 chưa chạy.
- Validation đã xem lỗi harness nên dùng lại chỉ là engineering regression, không held-out validation. Hai lượt cũ QUARANTINED được giữ trong aggregate evidence, không pool score.
- Amount/version gắn với split; cả50 templates dùng chung split. Đây là stress suite LOCAL_MOCK_V2, không MoMo/VNPay conformance, không600 logic độc lập hay production-readiness proof. Gold chưa HUMAN_VALIDATED.
- [measured_runs.json](docs/eda/measured_runs.json) giữ run/data/code/report hash lịch sử; [validation](validation/README.md) ghi các check trên bản main tích hợp mới. Không gán historical score cho source tree chưa đo lại.
- Bản tích hợp mới cũng đã được chạy riêng đủ300 rules trials, đạt249/300 với0 unsafe/false resolution và24/24 mutation controls. Kết quả/hash hiện tại ở [current_rules.json](validation/current_rules.json); không phải điểm Gemini.

## Bản đồ file

| Đường dẫn | Vai trò |
|---|---|
| benchmark/generate.py, scenarios.py, config.json | Sinh corpus/đối chứng deterministically |
| benchmark/validate.py, schema/ | Manifest, schema và invariant checks |
| benchmark/sandbox.py, runtime_public/ | Nguồn/clock/authorization MOCK và adapter app thật |
| benchmark/grader.py, mutation_audit.py | Chấm durable outcome độc lập với app verifier |
| benchmark/gemini_gateway.py, runner.py | Key ở evaluator, reserve trước gọi, worker không key/network |
| scripts/eda_benchmark.py, benchmark/eda.py | EDA tái lập, không model calls |
| docs/eda/ | Báo cáo, biểu đồ, CSV/JSON aggregate và provenance |
| TEAM_HANDOFF_VI.md | Tri: VNPay/payment; bạn+Phát: phần còn lại |

Không commit `.env.local`, `datasets/`, `runs/`, `evidence/`, `campaigns/`, `validation/local/` hoặc `.venv/`. Các guide/ZIP/DOCX riêng của chủ dự án được giữ ngoài gói bàn giao này.
