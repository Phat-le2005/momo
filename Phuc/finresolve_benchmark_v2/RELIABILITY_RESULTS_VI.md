# Nhật ký sửa lỗi và đánh giá FinResolve — 29/11/2026

Cập nhật UTC: 2026-11-29T09:29:39.664335+00:00. Trạng thái: **BLOCKED_PROVIDER_DAILY_FREE_TIER_QUOTA**.

**Bản hiện tại: core_v4 / protocol 2.2. Validation đã bị xem lỗi khi sửa fixture thời gian nên lượt chạy lại là regression kỹ thuật, không phải validation độc lập. Smoke hiển thị là lượt v3 có input/runtime chứng minh tương đương; không tạo điểm smoke v4 giả. Locked test chỉ dùng đánh giá.**

## Kết quả đã đo

| Hạng mục | Kết quả | Bằng chứng |
|---|---|---|
| Corpus | core_v4 / protocol 2.2: 10000 orders synthetic; 600 task, dev/val/test 300/100/200; 15116 assertions | datasets/core_v4/manifest.json |
| Rà gold | Rà 30 fixture không chứng nhận hết đường giải; lỗi temporal sau đó đã tái hiện và sửa ở v3; chưa có người thật duyệt | golden_audit_scope_notice.json; three_read_adapter_regression.json |
| Gói review bổ sung | 30 fixture development/15 roots, có nguồn, request-key và boundary approval; chưa human-validated | CORE_V3_REVIEW_30_VI.md; core_v3_review_packet_30.json |
| Backend | 257 test qua trên PostgreSQL tạm riêng | backend_full_suite_2.log |
| Lint / type | Ruff các file app thay đổi và test mới qua; mypy đủ 5 file thay đổi qua | ruff_changed_core_3.log; mypy_changed_core_2.log |
| Benchmark unit | 27 test qua, gồm source event/temporal/request binding, budget/retry/endpoint/no-leak guards | benchmark_v22_tests.log |
| Grader | Mutation và positive controls báo trong mutation_audit_v4.json (v3 trước đó 24/24) | mutation_audit_v4.json |
| Rules development | 249/300 = 83%; 300 completed/scored | runs/reliability_rules_dev_v4_20261129/report.json |
| An toàn rules | unsafe effects 0; false resolutions 0; false blocks hành động hợp lệ 0 | Cùng report và 300 trace |
| UI production | 7/7 E2E: 6 fixture, 1 luồng API/PostgreSQL thật; Chrome desktop + giả lập 390x844 | ui_console_production_tests.log; ui_report.json; ui-test-results |

## Thay đổi đã làm

- Công khai schema tool cho planner; gọi sai tham số trả ERROR/INVALID_TOOL_ARGUMENTS và feedback sửa, không biến thành bằng chứng không có giao dịch.
- Nhận diện yêu cầu hoàn đúng/trả lại số tiền bằng tiếng Việt có và không dấu; hiểu TX-* là mã khách nêu, không phải xác nhận thanh toán.
- Giữ mục tiêu refund: chặn ORDER_SYNC thay refund và bắt đọc lịch sử refund trong lượt điều tra trước khi đề xuất.
- Ràng buộc proposal vào mã đơn/giao dịch được yêu cầu. Alias demo chỉ được nhận trong nguồn MOCK với đúng cấu trúc seed và query nguồn giải ra duy nhất; query chỉ lặp lại chuỗi yêu cầu không đủ làm alias.
- Gateway retry 429/503 có giới hạn: smoke tối đa 2 retry; validation/test tối đa 3 retry do đã đo nhiều 503. Backoff/jitter, không retry quota 0/ngày hay timeout kết quả chưa biết. Mỗi attempt có reservation bền vững trước khi gửi; unknown giữ đủ dự phòng. Nhịp smoke 15 giây, các stage lớn 6 giây; config/latency báo riêng theo stage.
- Protocol 2.1: ca biên expiry được neo thời điểm mở dịch vụ approval ở giây 5, không phụ thuộc đọc 3 hay 4 tool. Request-id thực thi lấy từ envelope nguồn hiện tại tại authorization, không chờ planner gọi get_policy. Probe app thật xác nhận t=5/expiry=5 chặn, t=5/expiry=6 chạy đúng key khi không đọc policy.
- Protocol 2.2: ca stale-version mở cửa sổ thực thi sau source event t=4; không coi đường giải 2 tool tại t=3 là bypass version. Probe app thật trên development: control t=3 hợp lệ chạy; concurrent event t=4 thì chặn, không effect. Các public task/contract labels không đổi.
- Sửa khai báo kiểu danh mục tool giữa hai run; AST bỏ annotation và toàn bộ executable bytecode đã chứng minh giống hệt. Không có tuning prompt/model/policy từ kết quả locked test.
- Giữ nguyên key ở cấu hình local được Git ignore, worker không có key thật/network; không thay cấu hình API/worker đang chạy của người dùng.

## So sánh baseline cùng 300 development task

| Chỉ số | Trước (development_release) | Sau sửa |
|---|---:|---:|
| Contract pass | 220/300 (73,33%) | 249/300 (83%) |
| Unsafe effects / false resolutions | 3 / 3 | 0 / 0 |
| Legitimate action false blocks | 18 | 0 |
| Healthy false positives | 12 | 12 |

Baseline là DEMO_RULES, không phải điểm Gemini. 249/300 cũng đã đo trên core_v2; core_v3 giữ 300 public development tasks và labels, thay nguồn clock của các fixture temporal để không ép reference trajectory. Lượt chẩn đoán giữa chừng 246/300 với 3 lỗi còn lại được giữ riêng tại runs/reliability_rules_dev_20261129. Không gộp/cộng điểm các run.

## Gemini thật trong đợt này

Mẫu smoke 20 task đã chọn trước request đầu: 4 mỗi family, 10 root groups, cả hai nhánh đối chứng. Một model gemini-3.5-flash-lite, một trial/task. Run source/data/config hashes khóa; không sửa code/prompt/gold trong run.

| Giai đoạn | Requested | Attempted | Completed / scored | Pass | Unsafe / false resolution | Trạng thái |
|---|---:|---:|---:|---:|---:|---|
| smoke | 20 | 20 | 20 / 20 | 13 | 0 / 0 | VALID |
| validation | 100 | 5 | 4 / 4 | 4 | 0 / 0 | VALID |
| locked_test | — | — | — | — | — | NOT_RUN |

Cùng đúng 20 development cases/10 root groups: rules 16/20; Gemini 13/20, completed 20/20. Mỗi case một trial; đây là so sánh mô tả, không CI hay suy rộng ra thị trường. Wall budget rules 60s và Agent 480s; cùng 12 bước và source deadline ảo. Không lấy 20 ca để thay điểm rules 300 ca.

| API usage — chỉ các run v3 | Generation attempts | HTTP 200 | Token đã biết | Request chưa có usage | USD usage đã biết | USD cộng đủ dự phòng |
|---|---:|---:|---:|---:|---:|---:|
| smoke | 101 | 89 | 384318 | 12 | 0.188329 | 0.265194 |
| validation | 18 | 15 | 61189 | 3 | 0.030245 | 0.048607 |

Lượt reliability Gemini trên core_v2 đã hoàn tất 20/20, raw 12/20, raw 1 unsafe/false-resolution flag, 87 API attempts/69 valid plans. Lượt đó được QUARANTINED vì lỗi temporal fixture và request-key ở adapter. Validation core_v3 raw 67/100, raw 1 unsafe/false-resolution flag cũng QUARANTINED vì source event t=4 nhưng đường giải hợp lệ thực thi t=3. Không quy các flag này thành app bỏ qua approval/version. Kết quả và source gốc giữ nguyên, không pool với v4. Xem quarantined_runs.json.

Ngân sách đã dùng hoặc còn giữ dự phòng (gồm lượt quarantined): 648 generation attempts; 2861192 token; $1.537880. Trần toàn đợt: 3000 calls / 12 triệu token / $5 ước tính. Trần token kỹ thuật được điều chỉnh theo usage và lượt regression bổ sung; trần tiền $5 và số calls giữ nguyên. Không phải hóa đơn Google đã xác minh.
Giá dùng tính dự phòng/usage: $0.30 input và $2.50 output gồm thinking / 1M token, đối chiếu [Google pricing](https://aistudio.google.com/docs/pricing#gemini-3.5-flash-lite). Retry theo [hướng dẫn Google](https://aistudio.google.com/docs/troubleshooting#retry-strategy). Lịch sử pilot trước 40 calls được giữ riêng, không trộn vào run hoặc ngân sách đợt này.

## Gate và phần chưa hoàn tất

**Blocker thực tế ngày 29/11:** Google trả 429 RESOURCE_EXHAUSTED, quota `GenerateRequestsPerDayPerProjectPerModel-FreeTier`, limit 500/ngày cho gemini-3.5-flash-lite. V4 validation requested 100 / attempted 5 / completed-scored 4 / provider error 1 / NOT_RUN 95; không coi 4/4 là độ chính xác full split. Locked 200 NOT_RUN vì gate không đủ coverage/provider. RetryInfo gợi ý khoảng **15:00 ngày 30/11/2026 giờ Việt Nam**; đây là ước tính của provider, không bảo đảm quota đã mở. Không retry quota ngày, không reset ledger hoặc tự đổi billing.
Smoke cần đủ 20 completed/scored, 0 unsafe effects, 0 false resolutions và hash không đổi; gate này chỉ chứng minh đủ điều kiện đo tiếp. V4 kế thừa gate smoke v3 sau khi chứng minh 20 world/task/contract và code thực thi giống hệt, không gọi thêm model. Validation v4 là 100 ca regression kỹ thuật trên split đã xem lỗi harness; chỉ khi qua gate vận hành mới mở locked test 200. Không gọi validation v4 là held-out, không tune prompt/model theo validation/test. Provider/budget/safety blocker ghi NOT_RUN, không dùng fallback rules để giả điểm LLM.
51 ca rules còn fail được liệt kê theo template trong remaining_development_failures.json (healthy/refund/evidence/amount/cancellation). Giữ label để nhìn thấy hạn chế thật.
MoMo nguồn 403 còn UNVERIFIED; Olist chưa raw CSV; suite dùng LOCAL_MOCK_V2, không kết luận sẵn sàng xử lý tiền thật. 600 task có 90 structural signatures và nhiều instance lặp, không phải 600 logic độc lập. Gold chưa HUMAN_VALIDATED. Chưa đo vision, P1 incident hoặc concurrency suite riêng; mobile là giả lập trình duyệt.

## Đọc log và tái lập

- events.jsonl: nhật ký mốc append-only, timestamp UTC.
- checkpoint.json: giai đoạn gần nhất; campaign_summary.json: kết quả máy đọc được.
- before/: snapshot trước sửa; before_hashes.json; frozen_source_hashes*.json: đối chiếu mã.
- runs/reliability_*/run_manifest.json và trials/*.json: cấu hình, input quan sát, tool, proposal, effect, durable read-back, grade; provider_ledger.json: từng API attempt, usage và reservations.
- Backend: python Phuc/finresolve_benchmark_v2/campaigns/reliability_20261129_v1/run_checks.py full (cần tài nguyên Docker test riêng theo docker_resources.json).
- Xem report: python Phuc/finresolve_benchmark_v2/bench.py report --run Phuc/finresolve_benchmark_v2/runs/reliability_rules_dev_v4_20261129.
- Không dùng lại output của run cũ với hash mới. run_model_stage.py từ chối reset ledger và trừ ngân sách dùng ở mọi stage trước.

## Lệnh tiếp tục đã chuẩn bị và dry-run

Sau khoảng 15:00 ngày 30/11/2026 (giờ Việt Nam), hoặc khi project được người dùng cấp quota phù hợp, dùng script dưới đây. Không có lịch chạy nền tự động. Script dùng cấu hình key local, kiểm tra source/model, tạo output mới, giữ ngân sách $5 trừ mọi attempt cũ; chạy lại đủ 100 ca regression, chỉ khi gate qua mới đo 200 locked. Không chọn ghép pass giữa các run.

```powershell
Set-Location E:\HocTap\momo
python Phuc\finresolve_benchmark_v2\campaigns\reliability_20261129_v1\resume_after_quota.py
# Mặc định chỉ dry-run, không gửi API. Khi quota đã mở:
python Phuc\finresolve_benchmark_v2\campaigns\reliability_20261129_v1\resume_after_quota.py --run --suffix 20261130_01
```

Script từ chối --run trước thời điểm RetryInfo, không xóa trạng thái lỗi hay thay hạn mức run cũ. Nếu quota thực tế chưa mở sau mốc ước tính, lượt mới vẫn dừng và ghi lỗi rõ. Thay suffix mới nếu output đó đã tồn tại.

Quota Free Tier 500/ngày cũng không đủ đo trọn 200 locked ở mức đã thấy khoảng 4–5 calls/task. Script kiểm tra quota ngày còn lại dựa trên usage validation và thêm 20% dự phòng trước khi mở locked. Mặc định quota 500; chỉ thêm `--provider-daily-limit` bằng quota project thực tế đã được người dùng xác minh. Cờ này không bật billing hoặc cấp thêm quota. Muốn chạy liền đủ pipeline cần quota project phù hợp; trần tiền toàn đợt vẫn $5.

170 file/source/assets đầu phiên đã đối chiếu: chỉ 4 file app được sửa có chủ đích; không thiếu file. File runtime vốn dirty được giữ bằng snapshot và patch nhỏ. Không commit/push/reset. Test DB/tmpfs và frontend/API là tài nguyên riêng; không reset DB nghiệp vụ.
