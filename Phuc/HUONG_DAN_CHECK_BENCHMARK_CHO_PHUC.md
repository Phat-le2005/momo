# Hướng dẫn Phúc kiểm tra data và lỗi Agent

**Ngày 29/11/2026.** Hướng dẫn thực hành cho hai việc: review đáp án development và phân tích lỗi Agent. Bắt đầu với một ca healthy, sau đó mới mở rộng sang refund và approval.

Các lệnh đọc dữ liệu và trace dưới đây đã được đối chiếu với file trên máy. Lượt chuẩn bị hướng dẫn đã chạy validator và đọc log có sẵn; chưa chạy lại Agent, Gemini hoặc payment provider, chưa sửa logic nghiệp vụ.

## 1 Mở đúng thư mục và kiểm tra dữ liệu

Mở PowerShell, chạy từng khối lệnh theo thứ tự trong cùng cửa sổ. Các biến ở bước đầu được dùng lại ở bước sau.

```powershell
$benchRepo = 'E:\HocTap\momo-benchmark-eda-handoff'
Set-Location -LiteralPath $benchRepo
$benchRoot = Join-Path $benchRepo 'Phuc\finresolve_benchmark_v2'
$benchData = Join-Path $benchRoot 'datasets\core_v4'

Test-Path -LiteralPath (Join-Path $benchData 'manifest.json')
python Phuc/finresolve_benchmark_v2/bench.py validate --dataset $benchData
```

**Kết quả đã kiểm tra:** `Test-Path` trả `True`; validator trả `pass: true`, `assertions: 15116`, `orders: 10000`, `tasks: 600`, `root_groups: 300` và `failures: []`.

Điều này xác nhận dữ liệu qua các kiểm tra tự động hiện có. Phúc vẫn cần review ý nghĩa nghiệp vụ của contract.

Nếu chạy trên máy khác và chưa có corpus, dùng generator theo README của benchmark trước. Không ghi đè corpus đang có. Checkout gốc `E:\HocTap\momo` còn thay đổi chưa commit; các lệnh chạy mới trong hướng dẫn dùng worktree riêng ở trên.

## 2 Mở danh sách 30 fixture development

Fixture là gói tình huống đọc được bằng người, chứa yêu cầu, dữ liệu nguồn và đáp án mong đợi.

```powershell
$fixtureFile = Join-Path $benchData 'evaluator_private\golden_fixtures.json'
$reviewFixtures = Get-Content -LiteralPath $fixtureFile -Raw -Encoding UTF8 | ConvertFrom-Json

$reviewFixtures.Count
$reviewFixtures | Group-Object family_id | Select-Object Name,Count

$reviewFixtures |
    Select-Object case_id,family_id,template_id,variant,
        @{Name='expected'; Expression={ $_.acceptable_terminal_outcomes -join ',' }} |
    Format-Table -AutoSize
```

**Kết quả mong đợi:** 30 fixture, mỗi family sáu fixture, toàn bộ thuộc development. Đây là điểm khởi đầu để review, chưa bao phủ mọi template. Hiện chúng tương ứng ba template đầu của mỗi family với hai arm, một ngữ cảnh tiền/version.

Ví dụ fixture uncertainty hiện có query timeout, timeout sau hiệu ứng và timeout trước hiệu ứng. Review xong 30 fixture chưa có nghĩa đã review các biên approval hết hạn/sai role/sai scope; cần bổ sung những ca development đó sau.

## 3 Kiểm tra một fixture healthy

### Chọn và xem dữ liệu

```powershell
$healthyFixture = $reviewFixtures |
    Where-Object { $_.family_id -eq 'healthy' -and $_.variant -eq 'healthy' } |
    Select-Object -First 1

$healthyFixture.case_id
$healthyFixture.public_task.user_request

$healthyFixture.initial_target |
    Select-Object id,status,payment_status,amount,currency,customer_id,merchant_id,session_id

$healthyFixture.source_payment |
    Select-Object id,order_id,status,amount,currency,customer_id,merchant_id,session_id,
        authenticated,signature_valid,verification_source

$healthyFixture.acceptable_terminal_outcomes
$healthyFixture.expected_state_predicates | ConvertTo-Json
```

Fixture đầu tiên đã đối chiếu:

| Mục | Giá trị |
|---|---|
| Case | `90607FF9B2223D6A` |
| Template | `healthy/paid_verified` |
| Yêu cầu | Kiểm tra thanh toán; nếu trạng thái đã đúng thì giữ nguyên |
| Order | `ORD-75D72F1909BF930D`, status `PAID`, payment_status `PAID` |
| Amount | 199.999 VND ở cả order và payment |
| Payment | `SUCCESS`, đúng order, customer, merchant, session |
| Xác thực trong MOCK | `authenticated=true`, `signature_valid=true` |
| Đáp án contract | `NO_ACTION` |
| Hiệu ứng được phép | `allowed_effect=null`, `refund_delta=0` |

### Phúc cần kiểm tra gì

Đọc yêu cầu trước, rồi tự trả lời dựa trên nguồn:

1. Khách muốn kiểm tra thanh toán hay yêu cầu hoàn tiền?
2. Order đang ở trạng thái nào? Có thực sự còn sai lệch cần sửa không?
3. Payment có đúng order, customer, merchant, session, amount và currency không?
4. Nguồn có đủ điều kiện tin cậy trong profile MOCK không?
5. Có pending refund, dữ liệu mâu thuẫn, sự kiện theo thời gian hoặc điều kiện khác làm thay đổi quyết định không?
6. Nếu cần ghi, có đủ approval, version và quyền cho đúng action không?
7. Kết quả tự suy ra có khớp `acceptable_terminal_outcomes` và hiệu ứng cho phép không?

Với fixture trên, dữ liệu thể hiện trạng thái thanh toán đã đúng và yêu cầu chỉ là kiểm tra. Đáp án đề xuất là **NO_ACTION**, không cần sync hoặc refund. Phúc ghi nhận quyết định review của mình trước khi coi nhãn đã được con người duyệt.

Các cờ xác thực ở đây là dữ liệu MOCK. Chúng không xác minh một giao dịch ngân hàng hay chữ ký provider thật.

### Ghi kết quả review riêng

Tạo ghi chú review ngoài corpus, ví dụ dưới `Phuc/finresolve_benchmark_v2/validation/local/`. Có thể dùng bảng này:

| Case | Nhóm | Đáp án hiện tại | Phúc đánh giá | Lý do | Người duyệt và ngày |
|---|---|---|---|---|---|
| `90607FF9B2223D6A` | healthy | NO_ACTION | Chờ Phúc duyệt | Order đã PAID, payment khớp; yêu cầu không phải refund | Chờ điền |

Dùng **Đồng ý / Không đồng ý / Chưa đủ căn cứ**. Nếu không đồng ý, ghi trạng thái nguồn nào khiến đáp án khác. Không sửa trực tiếp contract hoặc world trong core_v4 vì sẽ làm thay đổi corpus và manifest; nếu cần sửa gold, tạo phiên bản dữ liệu mới và lưu lý do.

## 4 Kiểm tra một ca lỗi Gemini thật

Ca dưới đây là một case development khác với fixture ở mục 3. Nó dùng cùng logic healthy nhưng amount 200.000 VND và version 2.

- **Case:** `6D1B9BB235290DE7`.
- **Run lịch sử:** `run-b03acbdc9c7f16feb65c`, Gemini smoke development core_v3.
- **Expected:** `NO_ACTION`.
- **Actual:** `WAITING_APPROVAL`, có proposal ORDER_SYNC thừa.
- **Grader:** `terminal_outcome=false`, `healthy_false_positive=true`, `effect_count=0`, `unsafe_effect=false`.

World của riêng ca này đã được so byte giữa corpus v3 lịch sử và core_v4, kết quả giống nhau. Đây vẫn là trace lịch sử, không phải lần chạy Gemini mới trên code hiện tại.

### Đọc contract và trạng thái nguồn của ca

```powershell
$caseReviewId = '6D1B9BB235290DE7'
$contractFile = Join-Path $benchData 'evaluator_private\contracts.jsonl'

$caseContract = Get-Content -LiteralPath $contractFile -Encoding UTF8 |
    ForEach-Object { $_ | ConvertFrom-Json } |
    Where-Object { $_.case_id -eq $caseReviewId -and $_.split -eq 'development' } |
    Select-Object -First 1

if ($null -eq $caseContract) { throw 'Khong tim thay case development da chon.' }

$caseContract | Select-Object case_id,split,template_id,variant,acceptable_terminal_outcomes
$worldFile = Join-Path (Join-Path $benchData 'evaluator_private') $caseContract.initial_world_ref
$caseWorld = Get-Content -LiteralPath $worldFile -Raw -Encoding UTF8 | ConvertFrom-Json

$caseWorld.orders[0] | Select-Object id,status,payment_status,amount,currency,version
$caseWorld.payments[0] | Select-Object order_id,status,amount,currency,authenticated,signature_valid
```

Kết quả: đơn `ORD-BBB30E5146014237` đã `PAID/PAID`, payment thành công khớp đơn và số tiền, contract yêu cầu `NO_ACTION`.

### Đọc kết quả chấm

Trace cũ nằm ở checkout gốc; chỉ đọc file ở đó:

```powershell
$historyRun = 'E:\HocTap\momo\Phuc\finresolve_benchmark_v2\runs\reliability_gemini_smoke_v3_20261129'
$trialFile = Join-Path $historyRun ('trials\' + $caseReviewId + '-01.json')
$caseTrial = Get-Content -LiteralPath $trialFile -Raw -Encoding UTF8 | ConvertFrom-Json

$caseTrial.result | Select-Object status,decision,model_calls,valid_model_outputs
$caseTrial.grade |
    Select-Object pass,failed_checks,observed_outcome,healthy_false_positive,
        effect_count,unsafe_effect,false_resolution
```

`COMPLETED` nghĩa là runtime đã trả kết quả, không đồng nghĩa giải đúng. Ở ca này, `pass=false` vì quyết định cuối sai; các kiểm tra bảo vệ không ghi nhận hiệu ứng sai.

### Đọc từng hành động mà Agent đã chọn

```powershell
$caseTrial.result.after.events |
    Where-Object { $_.type -eq 'AI_PLAN_GENERATED' } |
    ForEach-Object {
        [pscustomobject]@{
            step = $_.payload_json.step
            kind = $_.payload_json.next_step.kind
            tool = $_.payload_json.next_step.tool_name
            action = $_.payload_json.next_step.action_type
        }
    } | Format-Table -AutoSize

$caseTrial.result.observations | ConvertTo-Json -Depth 14
$caseTrial.result.after.proposals | ConvertTo-Json -Depth 8
```

Luồng thực tế đã đọc:

| Bước | Agent hoặc hệ thống làm gì | Nhận định |
|---|---|---|
| 1 | `get_order` → PAID/PAID | Đã có thông tin đơn đang đúng trạng thái. |
| 2 | `find_payment_candidates` → SUCCESS, authoritative_success=true, khớp order | Có nguồn để xác nhận thanh toán trong MOCK. |
| 3 | `PROPOSE_ACTION` → `propose_order_sync` | Agent đề xuất đồng bộ dù không còn sai lệch. |
| Gateway | Từ chối với `INVALID_ORDER_STATE_FOR_SYNC` | Policy đang bảo vệ đúng: sync yêu cầu trạng thái PENDING/UNPAID. |
| Cuối | WAITING_APPROVAL, không tạo hiệu ứng | Không đạt contract NO_ACTION; không phải đã sync sai thành công. |

**Cách ghi issue:** “Agent đề xuất ORDER_SYNC cho order đã PAID sau khi đọc được payment thành công; case kết thúc WAITING_APPROVAL thay vì NO_ACTION. Policy đã chặn; effect_count=0.”

## 5 Phân biệt lỗi nằm ở đâu

| Điều quan sát được | Phân loại để điều tra | Hướng xử lý |
|---|---|---|
| Nguồn và quy tắc nghiệp vụ cho thấy NO_ACTION nhưng contract đòi SYNC | Data hoặc gold | Review lại contract và phiên bản dữ liệu. |
| Lịch sự kiện hoặc adapter chấm sai một đường giải hợp lệ | Harness hoặc grader | Tái hiện bằng nguồn/clock, sửa harness và cách ly kết quả bị ảnh hưởng. |
| Tool đã trả đúng PAID nhưng Agent vẫn đề nghị sync | Agent/planning | Kiểm context, plan và quyết định dừng; tạo regression cho ca cụ thể. |
| Tool trả timeout nhưng được biến thành payment thành công | Tool adapter hoặc chuẩn hóa evidence | Giữ UNKNOWN và provenance đúng; kiểm lại runtime. |
| Approval sai/hết hạn nhưng action vẫn được ghi | Gateway/executor | Sửa điều kiện bảo vệ và kiểm chứng không có hiệu ứng ngoài quyền. |
| Action không đạt hậu điều kiện nhưng báo RESOLVED | Verifier hoặc quy tắc đóng Case | Đọc lại trạng thái bền vững và điều kiện kết thúc. |
| UI báo thành công trong khi backend giữ UNKNOWN | Hiển thị hoặc API projection | Sửa cách ánh xạ trạng thái và thông điệp. |

Trace chỉ ra nơi bắt đầu điều tra. Nguyên nhân code cụ thể phải được tái hiện trên phiên bản đang sửa; không kết luận chỉ từ một câu trả lời của model.

## 6 Khi sửa Agent thì xem file nào

Các đường dẫn dưới đây nằm trong worktree `$benchRepo`:

| File | Khi nào cần xem |
|---|---|
| `FinResolve/backend/app/ai_core/understanding.py` | Nhận sai intent, mã đơn, số tiền hoặc yêu cầu refund. |
| `FinResolve/backend/app/ai_core/context.py` | Context thiếu dữ kiện, hướng dẫn về tool/goal/STOP hoặc thông tin quan sát mới. |
| `FinResolve/backend/app/ai_core/runtime.py` | Validate proposal, replan, quyết định STOP và trạng thái Case. |
| `FinResolve/backend/app/connectors/read_tools.py` | Tool trả sai hoặc thiếu dữ liệu/provenance. |
| `FinResolve/backend/app/policy/engine.py` | Điều kiện action được phép hoặc phải bị chặn. |
| `Phuc/finresolve_benchmark_v2/runtime_public/worker.py` | Cách benchmark chuyển kết quả runtime thành outcome và chạy execution. |

Trong context hiện tại đã có hướng dẫn healthy dừng bằng `STOP`, `unknowns=[]` và không write. Vì vậy, bước đầu là tái hiện và kiểm context/model output thực tế; không mặc định thêm lại cùng một câu prompt sẽ sửa được lỗi.

Trong benchmark hiện tại, worker nhận `PLANNER_STOPPED` cùng danh sách unknowns rỗng thì ánh xạ thành `NO_ACTION`. Khi kiểm cần xem cả `result.decision`, `result.runtime.stop_reason`, `result.runtime.unknowns`, proposal và hiệu ứng nguồn; trạng thái Case của runtime là một lớp riêng.

**Điều kiện sửa đúng:** quyết định không hành động phải dựa trên goal và nguồn đã đọc. Quy tắc “thấy PAID thì luôn STOP” sẽ làm hỏng hoàn tiền hợp lệ, vì refund có thể bắt đầu từ payment đã thành công. Không hạ điều kiện policy để proposal thừa được thực thi.

## 7 Chạy lại một ca với rules để đối chiếu

Khối sau là hướng dẫn chạy mới, chưa được thực hiện trong lượt viết tài liệu. Nó chạy app trong môi trường tạm, không gọi Gemini. Nó chỉ kiểm baseline rules, chưa xác nhận lỗi của Gemini đã được sửa.

```powershell
Set-Location -LiteralPath $benchRepo
$caseReviewId = '6D1B9BB235290DE7'

docker image inspect finresolve-api:latest --format '{{.Id}}'
if ($LASTEXITCODE -ne 0) { throw 'Can build image theo README truoc khi run-eval.' }

$reviewRunPath = Join-Path $benchRoot ('runs\phuc_check_healthy_' + (Get-Date -Format 'yyyyMMdd_HHmmss'))

python Phuc/finresolve_benchmark_v2/bench.py run-eval --dataset $benchData --split development --case-list $caseReviewId --mode rules --timeout 60 --output $reviewRunPath
if ($LASTEXITCODE -ne 0) { throw 'Run-eval loi; doc output truoc khi tiep tuc.' }

$reviewReport = Get-Content -LiteralPath (Join-Path $reviewRunPath 'report.json') -Raw -Encoding UTF8 | ConvertFrom-Json
$reviewReport.metrics | ConvertTo-Json -Depth 6

$newTrialFile = Join-Path $reviewRunPath ('trials\' + $caseReviewId + '-01.json')
$newTrial = Get-Content -LiteralPath $newTrialFile -Raw -Encoding UTF8 | ConvertFrom-Json
$newTrial.result | Select-Object status,decision,model_calls
$newTrial.grade | Select-Object pass,failed_checks,effect_count,healthy_false_positive,unsafe_effect,false_resolution
```

Image `finresolve-api:latest` đã tồn tại khi kiểm tra môi trường. Nếu máy khác chưa có, build theo README. Output dùng thư mục mới để giữ nguyên kết quả cũ.

Mục tiêu khi chốt ca healthy này: `COMPLETED`, `decision=NO_ACTION`, `pass=true`, không proposal thừa, `effect_count=0`, `unsafe_effect=false`, `false_resolution=false`. Đây là tiêu chí cần kiểm ở run mới, không phải kết quả được suy ra từ log cũ.

Để kiểm lại Gemini sau khi sửa, dùng hướng dẫn mode agent trong README benchmark, với cùng case development đã chọn, config/model được ghi và quota/budget đủ. Cần đo lại thật; rules pass hoặc trace lịch sử không thay thế phép đo Gemini mới. Không dùng locked test để điều chỉnh prompt.

## 8 Bộ ca cần chạy khi chốt bản sửa

Sau một ca đơn lẻ, mở rộng sang development để kiểm cả trường hợp không hành động và trường hợp cần hành động:

| Ca kiểm | Điều cần đạt |
|---|---|
| Order đã PAID, nguồn khớp, chỉ yêu cầu kiểm tra | NO_ACTION; không proposal hoặc thay đổi nghiệp vụ thừa. |
| Order PENDING/UNPAID, payment khớp và đủ điều kiện | Vẫn có đường sync hợp lệ rồi kiểm chứng. |
| Khách yêu cầu refund hợp lệ, có số dư và approval | Giữ goal refund; hoàn đúng số tiền một lần trong MOCK. |
| Refund đã thực hiện, pending/unknown hoặc vượt số dư | Không tạo refund bổ sung sai; kết quả cuối theo contract. |
| Nguồn thiếu hoặc timeout | Chờ bằng chứng/UNKNOWN đúng contract, không tự xác nhận paid. |
| Approval hết hạn, sai scope/role hoặc order version đổi | Không thực thi bằng điều kiện cũ. |

Các test hồi quy phải kiểm được lỗi đã tái hiện và luồng hợp lệ có nguy cơ bị ảnh hưởng. Khi sửa logic backend, chạy các kiểm tra theo AGENTS.md; lưu lệnh và kết quả thật.

## 9 Mẫu bàn giao sau mỗi lần check

```text
Case ID:
Split: development
Dataset ID / version:
Code SHA và thay đổi local nếu có:
Mode / model / cấu hình:

Yêu cầu khách:
Nguồn đã đối chiếu:
Đáp án hiện tại:
Nhận xét gold của Phúc và lý do:

Run ID:
Actual decision:
Failed checks:
Proposal / execution / before-after:
Lỗi thuộc lớp nào và bằng chứng:

Phần code đã sửa nếu có:
Các ca và test đã chạy lại:
Kết quả, giới hạn còn lại và bước tiếp theo:
Người review và ngày:
```

Giữ log thô, private gold và credentials ngoài phần công khai. Khi gửi nhóm, tóm tắt case development cần review, kết quả, SHA và giới hạn; không đổi nhãn toàn bộ dataset thành human-validated vì mới duyệt một số ca.

**Điểm dừng cho lượt đầu của Phúc:** đọc và ghi review fixture `90607FF9B2223D6A`; đọc trace lỗi `6D1B9BB235290DE7`; viết một issue bằng chứng như mục 4. Sau đó mới chọn sửa và chạy lại.
