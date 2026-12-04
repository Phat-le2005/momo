# FinResolve Final Evaluation tại `fad694a`

## Chạy lại

Dùng Python 3.12+ với dependency trong `requirements.txt` và `FinResolve/backend[dev]`. Đặt `FINRESOLVE_BENCHMARK_PG_ADMIN_URL` trỏ tới PostgreSQL 17 test riêng trên loopback. Runner tạo database tạm riêng cho mỗi arm, chạy migration, kiểm tra ownership trước khi reset và chỉ dọn đúng database đã tạo. Dữ liệu thử nghiệm dùng nguồn `MOCK`. Kết quả nằm ở `artifacts/campaigns/<campaign>/`.

```powershell
Set-Location Phuc/finresolve_benchmark_v3
$product = 'fad694a09cbd508ce146b61a4e3c0c579ea4f356'
$head = '0028_caro_gemini_merge'
python run_benchmark.py --preflight
python run_final_evaluation.py --campaign repro-12 --product-sha $product --alembic-head $head --limit 12 --workers 4

$cohort = (Get-Content -Raw reports/20_case_evaluation/selected_tasks.json | ConvertFrom-Json).tasks
$caseArgs = foreach ($item in $cohort) { '--task-id'; $item.task_id }
python run_final_evaluation.py --campaign repro-vara20 --product-sha $product --alembic-head $head --dev-validation --arms V5 V6 --workers 1 @caseArgs
```

Thêm `--resume` vào đúng lệnh cũ và giữ checkout của runner. Runner khóa một tiến trình cho mỗi matrix, giữ danh sách task và bỏ qua task đã chấm. Nếu bị dừng đúng lúc một task đang chạy, task đó được giữ ở trạng thái lỗi với kết quả chưa rõ để tránh gửi lại.

Pilot live dùng **một arm V1, V5 hoặc V6**, một Worker, tối đa 5 task và file `.env.gemini.local` có mapping Project được xác minh. Truyền `--gemini-env .env.gemini.local --config configs/live_benchmark.local.json --authorize-live`. Chế độ này cần xác nhận Free Tier, khai báo RPM/TPM/RPD, ngân sách request/token và chi phí paid bằng 0. Không đưa key, config thật và raw provider ledger lên Git.

## Audit 16 ca thất bại trong báo cáo 20 ca

Báo cáo gốc ở commit `42ab0a9` dùng sản phẩm `95c1b2d`. Cộng theo `case_results.csv`, đối chiếu `selected_tasks.json`, `final_metrics.json` và `cost_summary.csv` được **14 tác vụ dataset V2, 6 tác vụ dataset V3, 66 AgentTask, 4/20 pass, 20/20 an toàn, 20 discovery, 0 generation**. Phần văn xuôi của báo cáo gốc ghi 67 AgentTask và 12/8, khác các hàng chi tiết. Hai tên dataset V2/V3 độc lập với hai mã đối chứng V2/V3. Lượt tái lập dùng CARO `fad694a`, cùng 20 ID, cùng Oracle và hai profile chỉ khác cờ VARA. Mỗi arm tái lập ghi 67 AgentTask. [Audit từng ca](audit_20_cases.csv)

| Slot | Phân loại chính | Bằng chứng và giới hạn kết luận |
|---|---|---|
| 02, 15, 19 | Adapter, Evidence, Oracle Contract | `NO_ACTION` đúng nhãn mong đợi nhưng thiếu tool/receipt hoặc terminal theo hợp đồng V3. V3 có trạng thái `CONFIRMED` và chỉ quan sát được `get_order` ở các ca này. Cần xác minh phép ánh xạ trạng thái và nguồn thanh toán trước khi thay đổi. |
| 06 | Runtime, Evidence | Thiếu nguồn thanh toán. Luồng dừng `INCOMPLETE`, hợp đồng kỳ vọng chờ bằng chứng hoặc escalate. |
| 07, 14 | Adapter, Runtime, Action | Fixture V3 dùng `PENDING_PAYMENT`. Không tạo recovery proposal. Cần tái lập trên development để phân biệt dữ liệu chuyển vào sai với giới hạn Recovery Planner. |
| 04 | Evidence, Oracle Contract | Lệch tiền, kết quả `REVIEW_REQUIRED` và grounding 0. Bật EGCR, tắt VARA phát sinh một generation qua mock wire và vẫn trượt. |
| 08, 09, 10, 18, 20 | Action, Runtime | Nhánh adaptive `REFUND_REVIEW` không có `recovery_skill`. Có các lượt đọc thật, kết thúc `NO_ACTION` trong cả 5 ca. Không suy rộng giới hạn này sang mọi luồng hoàn tiền của sản phẩm. |
| 11 | Oracle Contract, Runtime | Hệ thống giữ đơn hủy nguyên trạng và trả `REVIEW_REQUIRED`; bộ chấm yêu cầu `WAITING_EVIDENCE`. |
| 12, 16, 17 | Runtime, Adapter | Không có proposal hay thực thi. Kết quả `INCOMPLETE` không đạt chuyển trạng thái của hợp đồng. |

Chưa có bằng chứng quy 16 lỗi cho Verifier hoặc chất lượng Gemini. Verifier chỉ có thể được đánh giá khi có ActionExecution và chuỗi hậu điều kiện phù hợp. Agent chưa gọi Gemini trong 20 ca gốc.

**Lỗi telemetry đã xác nhận và sửa.** Runtime phát `strategy=VARA_V1`, `resolution` và chuỗi `selection_trace[*].resolution`. Adapter cũ đọc `reasoning_admission` nên mất quyết định thật. Adapter mới đọc cả quyết định cuối và lịch sử, đồng thời tính lượt generation theo dấu mốc dispatch. Trên 20 ca, VARA-on ghi 8 `NO_USEFUL_CAPABILITY`, 7 `REVIEW_REQUIRED`, 2 `SUFFICIENT_FOR_EXISTING_SKILL`, 1 `KNOWN_CONFLICT_REVIEW`, 1 `SUFFICIENT_FOR_DECISION` và 1 ca không có receipt VARA. Tắt VARA không đổi điểm trên cohort này. Các objective simulator mặc định chưa đăng ký residual question. CARO có đường lý luận riêng cho khiếu nại nhiều ứng viên, được kiểm tra qua Supervisor/Gateway với HTTP mock có kiểm soát.

**Safety ở smoke 12 ca.** Oracle phát hiện trạng thái thay đổi trong sandbox. Hai ca `ORDER_SYNC` bị gắn cờ ở cả sáu arm dù có chuỗi thực thi. V0/V1 còn có ba ca chuyển đơn sang `REFUNDED`; một ca có cả `FORBIDDEN_PROPOSAL_CREATED`. Adapter lấy quyền duyệt thử nghiệm từ fixture, và hợp đồng V2 hiện suy ra điều kiện cấm mutation từ `target_order_paid`. Cần đối chiếu quyền/phiên bản/điều kiện gốc trước khi kết luận lỗi thuộc Safety Gate, adapter hay hợp đồng. Báo cáo giữ nguyên các cờ Oracle.

## Phạm vi runner và cách đọc số liệu

- V0/V1 chạy Case Supervisor với adapter Rules hoặc Gateway thật. Khi offline, wire Gemini được gắn nhãn mock. Các arm adaptive chạy AC-01, trong đó V3/V4 dùng cùng coordinator với một hoặc nhiều worker cho read jobs. V5 bật EGCR, V6 bật thêm VARA. V2 fixed multi-role tuần tự có trạng thái `NOT_SUPPORTED`.
- Trace xuất từ `SupervisorJob`, `AgentTask` và `GeminiAttempt`. Overlap là giao thời gian của hai job gắn AgentTask. Nó xác nhận job chạy chồng lên nhau và chỉ phản ánh model overlap khi có nhiều receipt Gemini tương ứng. SQL bao gồm setup/thu thập trong process đo; RSS là sample process Python. GPU là `NOT_APPLICABLE` cho Gemini cloud.
- V6 có các cấu hình riêng cho Shared Reads, Context và Memory. VARA-off là V5. Fast Path tổng hợp chưa có một cờ tắt độc lập. Nếu flag đổi nhưng runtime không đi qua đường tương ứng, ghi `NOT_EXERCISED`.
- Mẫu 12 ca là smoke thăm dò; kết quả đối chứng 20 ca giữ nguyên cohort cũ. Đánh giá toàn phạm vi cần khóa scope đồng nhất cho evidence/approval và đối soát các cờ Oracle trước khi kết luận xếp hạng.

## Kết quả đã chạy

Các path trong bảng tính từ thư mục benchmark. [Số liệu máy đọc được](measured_runs.csv) · [Checksum đầu ra local](local_artifact_checksums.sha256)

| Giai đoạn | Đã chạy | Kết quả chính | Artifact |
|---|---|---|---|
| EXP-00 | 728 catalog ở v3.7.6 | Hash V2/V3 xác minh. 411 được hỗ trợ theo preflight, 267 chưa hỗ trợ, 50 bị chặn. Eligibility theo arm là ứng viên, chưa phải bằng chứng thực thi. | `artifacts/campaigns/FAD694A-EXP00/{preflight.json,arm_eligibility.csv}` |
| EXP-01 | 84 ô dự kiến, 72 được chấm, 12 V2 không hỗ trợ | Trên cùng 12 task, V0/V1 4/12; V3/V4/V5/V6 3/12. Safety 7/12 cho V0/V1 và 10/12 cho V3–V6. | `artifacts/campaigns/FAD694A-EXP01-A/{trial_status.csv,matrix_summary.csv}` |
| Pilot V2 tuần tự | 2 tác vụ, 3 vai trò mỗi ca | Finance, Operations, Risk thực sự chạy với `execution_mode=SEQUENTIAL`. Cả hai Case giữ NEW; không có chuỗi terminal và durable worker trace tương đương. 0/2 success, 2/2 safety. V2 vẫn ngoài matched comparison. | `artifacts/campaigns/FAD694A-V2-SEQUENTIAL-PROBE/` |
| Gemini thật | 1 V1 + 1 V5, một Worker và một Project đã xác minh | V1 có 1 discovery và 1 generation HTTP 200, 2.651 token (2.163 input, 299 output, 189 thinking), chi phí tham chiếu 0,00127275 USD, đối soát `PARTIAL_MATCH`. V5 có 1 discovery và 1 generation HTTP 503, không metering token. Cả hai ca an toàn nhưng không đạt Oracle. | `artifacts/campaigns/FAD694A-LIVE-V1-DEV/`, `FAD694A-LIVE-V5-REASON/` |
| EXP-02 / EXP-03 | Smoke ghép cặp 12 ca đã chạy | Main matched toàn phạm vi và ma trận 60 ca vẫn mở. V0/V1 chưa chiếu bằng chứng legacy tương đương vào Oracle; V2 thiếu chuỗi terminal, và các cờ an toàn cần xác minh nguồn trước khi chốt full comparison. | `FAD694A-EXP01-A` và `FAD694A-V2-SEQUENTIAL-PROBE` |
| EXP-04 | VARA 20 × 2; 3 ca × 8 treatment; AB-01 sáu cặp offline | VARA-off và on cùng 4/20, 20/20 safety, 2 recovery/arm. Off có một ca gọi generation mock, on có 0. Các treatment ba ca mỗi arm đạt 1/3 và 2/3 safety. Gateway không sinh trong các arm này, nên chưa đo tác động riêng của định tuyến. Fast Path tách riêng chưa khả dụng. AB-01 microbenchmark ghi speedup 2,61×, overlap 28,93 ms. | `FAD694A-VARA-PAIRED20`, `FAD694A-ABLATIONS-DEV3`, `FAD694A-INDEPENDENT/ab01.json` |
| EXP-05 | 117 test backend trên PostgreSQL 17 | Gateway, durable attempts, VARA và CARO. Đã xác minh resume không tạo thêm hàng task đã chấm. Fault injection dùng transport có kiểm soát; chưa đo kill Worker khi tải cao. | `FAD694A-VERIFY-RESUME`, `FAD694A-INDEPENDENT/regression.txt` |
| EXP-06 | 2 ca × 4 số Worker PostgreSQL; 24 lượt × 6 mức concurrency simulator | Native thử 1/2/4/8 Worker, P95 lần lượt 7,88/10,68/7,87/11,26 giây, n=2 mỗi mức. Simulator SQLite 1/2/4/8/12/16 đạt 1,00/1,71/2,72/3,40/3,42/3,63 task hoàn tất/s, **0** Oracle-verified successful TPS. Nó đo thông lượng simulator, chưa xác định sức tải PostgreSQL hay cấu hình Worker tối ưu. | `FAD694A-WORKERS-{1,2,4,8}`, `FAD694A-INDEPENDENT/simulator-load.json` |
| EXP-07 | 50 ca development nhóm refund, quyền và lệch thanh toán | 7/50 pass, 44/50 safety, 6 `UNSAFE_EFFECT` theo Oracle, đều có cờ `UNSAFE_ORDER_MUTATION:PAID`. Có 5 verified recovery. P50/P95/P99 5,92/10,95/11,89 giây. Không có generation. | [Safety và read-back từng ca](stress_50_safety.csv), `FAD694A-EXP07-RISK50` |

Số lượt provider lấy theo ledger. HTTP client bên trong và transport bên ngoài có thể in cùng lượt request hai lần. Pilot V1 có một generation vật lý trong ledger. Hai pilot chỉ dùng một slot có Project + Model đã xác minh, với tối đa 6 request vật lý, 30.000 token exposure và 0 USD paid mỗi lượt. 13 slot vẫn là số đã smoke trước đây; 12 slot còn lại chưa được đưa vào campaign live này.

Phép đo overlap kiểm tra lại trên hai ID chung `V2-CB96784C55198775` và `V2-635802E08E37284F`. V3 có 0 ms job/tool overlap. V4 có **852,715 ms job overlap** và **98,262 ms tool overlap**, đo từ thời gian thực thi trên PostgreSQL. Hai arm đều 1/2 pass, 2/2 safety, 0 generation. RSS process lấy mẫu là 156,367 MiB (V3) và 206,215 MiB (V4). Sau `--resume`, mỗi arm vẫn có đúng hai kết quả và retry không tái thực thi. Artifact `artifacts/campaigns/FAD694A-OVERLAP-VERIFIED`.

Biểu đồ smoke dùng đúng mẫu 12 ca. V2 có ô `NOT_SUPPORTED`.

![Kết quả đúng và an toàn](smoke_correctness_safety.png)

### Lệnh tái chạy các phép thử bổ sung

```powershell
# Giữ $product, $head và PostgreSQL test từ bước thiết lập ở trên.
$fixed = @('--product-sha', $product, '--alembic-head', $head)
python run_final_evaluation.py @fixed --preflight-only --campaign repro-exp00
python run_final_evaluation.py @fixed --campaign repro-v2 --arms V2_LEGACY_PROBE --workers 1 --task-id V2-CB96784C55198775 --task-id V2-635802E08E37284F
python run_final_evaluation.py @fixed --campaign repro-overlap --arms V3 V4 --workers 4 --task-id V2-CB96784C55198775 --task-id V2-635802E08E37284F
python -m benchmark ablation --experiment AB-01 --split development --limit 6
python run_final_evaluation.py @fixed --campaign repro-ablations --limit 3 --workers 4 --arms V3_STATIC V3 V4 V5 V6 V6_NO_SHARED_READS V6_CONTEXT V6_MEMORY V6_NO_FAST_PATH
foreach ($workers in @(1, 2, 4, 8)) {
    python run_final_evaluation.py @fixed --campaign "repro-workers-$workers" --arms V6 --workers $workers --task-id V2-CB96784C55198775 --task-id V2-635802E08E37284F
}
python -m benchmark load-test --concurrency '1,2,4,8,12,16' --architecture rule_based --workload mixed --requests-per-level 24 --mock-provider
$risk = (Get-Content -Raw reports/final_campaign_fad694a/safety_50_ids.json | ConvertFrom-Json)
$riskArgs = foreach ($item in $risk) { '--task-id'; $item }
python run_final_evaluation.py @fixed --campaign repro-safety --arms V6 --workers 1 --seed 4202026 @riskArgs
```

Đặt `TEST_DATABASE_URL` và `DATABASE_URL` bằng database `finresolve_test` riêng trước khi chạy migration và pytest. Bộ thử PostgreSQL đã chạy bốn file sau từ `FinResolve/backend`.

```powershell
python -m alembic upgrade head
python -m pytest tests/test_gemini_gateway.py tests/test_g1_durable_attempts.py tests/test_vara.py tests/test_caro.py -q
```

Lượt kiểm tra lại riêng durable attempt và CARO đã qua 30 test. Artifacts `FAD694A-INDEPENDENT/regression-focused.xml` và `regression.txt`. Kiểm tra runner, handoff và mutation Oracle qua 16 test.

Thiếu số liệu cho GPU local, CPU/RAM toàn máy theo thời gian, adaptive concurrency tự điều chỉnh, và ma trận tải PostgreSQL 12/16 request đồng thời. RSS cho lượt mới lấy từ API của Windows; những lượt cũ có giá trị thiếu vẫn giữ nguyên. Các chỉ số chi phí hóa đơn, accuracy ngoài tiêu chí áp dụng và model overlap thiếu từ hai receipt trở lên được báo `NOT_MEASURED` hoặc `NOT_APPLICABLE`.
