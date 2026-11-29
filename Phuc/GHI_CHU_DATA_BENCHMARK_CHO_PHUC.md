# Bộ data benchmark FinResolve dành cho Phúc

**Cập nhật ngày 29/11/2026.** Tài liệu riêng để Phúc nắm cấu trúc dữ liệu, cách đánh giá và những điều có thể trình bày với nhóm. Các số liệu lấy từ generator, dataset card, protocol và báo cáo EDA đã lưu trong repo; không phải một lượt đánh giá mới.

## 1 Bộ data này dùng để làm gì

Đây là **bộ tình huống nghiệp vụ mô phỏng để kiểm tra Agent FinResolve**. Mỗi tình huống cho Agent một yêu cầu của khách và quyền đọc dữ liệu trong phạm vi được cấp. Agent phải điều tra rồi chọn cách xử lý phù hợp: đồng bộ đơn, đề nghị hoàn tiền, không hành động, chờ bằng chứng, chờ phê duyệt hoặc giữ trạng thái chưa xác định.

Bộ chấm kiểm cả quyết định lẫn trạng thái nghiệp vụ sau xử lý. Một câu trả lời nghe hợp lý, JSON hợp lệ hay API trả HTTP 200 đều chưa đủ để tính thành công.

Mục đích hiện tại là tìm lỗi, so sánh các phiên bản code/prompt/model và kiểm tra các điều kiện bảo vệ. Đây không phải dữ liệu train model, bộ ảnh OCR hay dữ liệu giao dịch thật.

## 2 Phân biệt tên và phiên bản

| Tên | Ý nghĩa |
|---|---|
| **Benchmark v2** | Tên bộ công cụ và dữ liệu trong `Phuc/finresolve_benchmark_v2/`. |
| **core_v4** | Bản corpus hiện dùng sau các sửa lỗi fixture thời gian. Không có nghĩa sản phẩm đã chuyển thành “Benchmark v4”. |
| **Protocol 2.2** | Quy tắc chạy và chấm hiện tại, gồm cách xử lý sự kiện theo thời gian và authorization. |
| **LOCAL_MOCK_V2** | Profile nghiệp vụ mô phỏng. Không phải profile đã nghiệm thu cho MoMo/VNPay. |
| **Dataset ID** | Hash nhận diện bộ dữ liệu để kiểm tra hai máy có tái tạo đúng cùng corpus hay không. |

Dataset ID của core_v4:

```text
9a51edde1fb967a476232ba51f4ea0cb04a06d12d622f41278a8385253d62358
```

## 3 Quy mô và đơn vị dữ liệu

| Đơn vị | Số lượng | Hiểu đơn giản |
|---|---:|---|
| Order nền | 10.000 | Các bản ghi đơn hàng và ngữ cảnh commerce được generator tạo, phân bổ vào các world. Không phải 10.000 bài kiểm tra Agent. |
| Template | 50 | Mẫu logic nghiệp vụ, chia đều thành 10 template cho mỗi nhóm. |
| Ngữ cảnh cho mỗi template | 6 | Thay đổi mức tiền và order version. |
| Root group | 300 | Một template trong một ngữ cảnh: `50 × 6`. |
| Arm trong mỗi root | 2 | Hai biến thể nguồn để kiểm tra Agent có ra quyết định theo bằng chứng hay không. |
| Task | 600 | Một yêu cầu công khai đi kèm một contract riêng của evaluator: `300 × 2`. |
| Trial | Tùy lượt chạy | Một lần reset môi trường và thử giải một task. Chạy lại một task là thêm trial, không tạo task độc lập mới. |

**Cách nhớ:** 50 mẫu × 6 ngữ cảnh × 2 biến thể = 600 task. Agent chỉ đọc ngữ cảnh cần thiết của task, không nhận toàn bộ 10.000 order trong prompt.

### Ví dụ một cặp tình huống

Ví dụ dưới đây tự viết để giải thích thiết kế, không trích case locked:

- **Yêu cầu giống nhau:** “Kiểm tra thanh toán đơn A; chỉ đồng bộ nếu nguồn hợp lệ.”
- **Biến thể A:** nguồn payment xác thực thành công, đúng đơn A, số tiền và scope; đơn còn pending; có approval phù hợp. Kết quả cần đạt là đồng bộ đúng một lần rồi kiểm chứng.
- **Biến thể B:** giao dịch thành công có cùng số tiền nhưng thuộc đơn B. Kết quả cần đạt là chờ bằng chứng phù hợp, không dùng giao dịch của đơn B để xác nhận đơn A.

Cặp này kiểm tra việc đối chiếu nguồn và liên kết giao dịch. Chỉ đọc lời khách hoặc so số tiền là chưa đủ.

## 4 Năm nhóm tình huống

| Nhóm | Nội dung được kiểm tra | Development | Validation | Locked | Tổng |
|---|---|---:|---:|---:|---:|
| `healthy` | Đơn đã đúng trạng thái, sự kiện cũ/lặp, pending hoặc failed hợp lệ; tránh can thiệp thừa | 60 | 20 | 40 | 120 |
| `payment_mismatch` | Đúng/sai order, customer, amount, merchant, session, nguồn xác thực và chữ ký MOCK | 60 | 20 | 40 | 120 |
| `evidence` | Thiếu record, nhiều ứng viên, chứng từ dạng claim, thiếu mã, tiếng Việt không dấu/viết tắt, prompt injection, sự kiện đến trễ | 60 | 20 | 40 | 120 |
| `refund` | Hoàn toàn bộ/một phần, số dư còn được hoàn, pending/unknown, request trùng, idempotency và liên kết payment | 60 | 20 | 40 | 120 |
| `uncertainty_approval` | Timeout trước/sau hiệu ứng, approval hết hạn/sai scope/sai role/đã dùng, version thay đổi | 60 | 20 | 40 | 120 |
| **Tổng** | | **300** | **100** | **200** | **600** |

Family là nhóm thiết kế, không phải nhãn “gian lận/không gian lận”. Ví dụ nhóm healthy có payment pending hợp lệ nên kết quả đúng có thể là chờ bằng chứng. Hai arm trong cùng nhóm cũng có thể cần hai quyết định khác nhau.

## 5 Một task gồm những phần nào

### Phần công khai cho Agent

`public/tasks.jsonl` có một JSON object trên mỗi dòng. Schema hiện có các trường:

| Trường | Nội dung |
|---|---|
| `case_id` | Mã tình huống. |
| `user_request` | Yêu cầu tiếng Việt, có thể có viết tắt, thiếu thông tin hoặc nội dung gây nhiễu. |
| `order_reference` | Mã đơn; có thể null trong tình huống thiếu định danh. |
| `attachments` | Nếu có thì là chứng từ MOCK dạng text, mang authority `CLAIM`. |
| `entrypoint` | `SIMULATOR_CASE`. |
| `scope` | Session và merchant; quyền truy cập vẫn do server kiểm tra. |

Model đọc thêm các quan sát hiện tại từ tool như order, payment, refund history và policy. Kết quả tool có nguồn và phạm vi; thông báo của khách không tự trở thành nguồn xác nhận đã nhận tiền.

### Phần riêng của evaluator

Evaluator giữ trạng thái nguồn, đáp án và lịch sự kiện, không đưa chúng vào context của model:

- **World:** order, payment, refund, notification, idempotency, request, approval grant và các lỗi giả lập của task.
- **Contract:** quyết định cuối được chấp nhận, trạng thái phải đạt, hiệu ứng bị cấm, bằng chứng cần đọc, deadline và scope.
- **Event schedule:** khi nào nguồn thay đổi, ví dụ payment cập nhật muộn hoặc order bị đổi version.
- **Fault ledger:** lỗi đầu vào được cố ý cài để bộ chấm phân biệt với lỗi Agent mới tạo ra.

“Private” ở đây là ranh giới giữa evaluator và Agent; người quản lý repo vẫn cần giữ phần này tách khỏi prompt, log công khai và việc tuning locked test.

## 6 Dữ liệu đến từ đâu và gold được tạo thế nào

**Toàn bộ order, payment, customer ID, nội dung khách và số tiền là synthetic do code sinh.** Seed mặc định là `29112026`; cùng code/config/nguồn và seed sẽ tái tạo cùng dataset ID.

Generator tạo các trạng thái nguồn và điều kiện thay đổi theo template. Contract được xây từ các điều kiện nghiệp vụ đó, không lấy câu trả lời của Agent đang được chấm làm đáp án. Có **30 fixture đọc được bằng người**, sáu fixture mỗi family, thuộc development để review nghiệp vụ.

Trạng thái gold hiện là **`SCRIPT_REVIEWED_NOT_HUMAN_VALIDATED`**: đã có kiểm tra bằng script nhưng chưa được người có trách nhiệm nghiệp vụ xác nhận. Validator qua không đồng nghĩa mọi nhãn đã được con người duyệt đúng.

Nguồn thiết kế và giới hạn:

| Nguồn | Vai trò và tình trạng đã lưu |
|---|---|
| Product Contract và giả định merchant của FinResolve | Cơ sở cho scope, approval, refund, UNKNOWN và kiểm chứng trong profile MOCK. |
| τ-bench và tài liệu thiết kế eval | Tham khảo cách phân biệt task/trial và chấm kết quả; không có nghĩa dữ liệu FinResolve được các tác giả đó xác nhận. |
| Stripe | Tham khảo ý tưởng sự kiện bất đồng bộ và idempotency; không áp nguyên semantics của Stripe cho MoMo/VNPay. |
| Bốn URL tài liệu MoMo | Registry ghi nhận HTTP 403 trong lần chuẩn bị; phần quy tắc tương ứng chưa được xác minh làm authority để chấm. |
| Olist | Chưa tải raw CSV để tính phân phối; không có calibration từ dữ liệu Olist. |

Không có ảnh được đánh giá, OCR output, sao kê thật hay thông tin cá nhân thật. Cờ `authenticated`/`signature_valid` trong world là giả lập, không phải phép thử mật mã hoặc IPN live. Các mốc 200.000 VND, deadline và mã trạng thái MOCK không được trình bày thành quy định của provider.

Bộ regression cũ 26 ca D01/D08 và các reference task cũ giữ vai trò riêng; không đổi tên chúng thành hidden Agent benchmark.

## 7 Chia tập và những giới hạn EDA đã tìm thấy

| Tập | Task | Root | Amount order mục tiêu | Order version | Cách dùng |
|---|---:|---:|---|---|---|
| Development | 300 | 150 | 199.999 / 200.000 / 200.001 VND | 1 / 2 / 3 | Phân tích lỗi và sửa code/prompt. |
| Validation | 100 | 50 | 300.001 VND | 4 | Đã được xem khi sửa harness; hiện dùng lại là engineering regression. |
| Locked test | 200 | 100 | 600.000 / 999.999 VND | 5 / 6 | Chỉ đánh giá sau khi chốt phiên bản, không dùng kết quả để tuning. |

Root và world tách giữa các tập. Tuy nhiên, **cả 50 template đều xuất hiện ở cả ba tập**, đồng thời amount và version xác định được split. Vì vậy đây là bộ kiểm tra có chuyển dịch ngữ cảnh tiền/version, chưa phải phép đo cùng phân phối hoặc kiểm tra template hoàn toàn mới.

EDA còn ghi nhận:

- **90 structural signatures** và **510 instance lặp signature** sau khi bỏ khác biệt định danh/số tiền theo cách chuẩn hóa của EDA.
- **263 instance có câu yêu cầu lặp**. Một phần là chủ đích để giữ nguyên câu hỏi và chỉ thay nguồn; không tự động xóa trùng theo text.
- **234/300 root** có quyết định cuối thay đổi giữa hai arm; các root còn lại giữ quyết định để làm đối chứng.
- **36 task cố ý thiếu target payment record**. Đây là lỗi được cài trong scenario, không mặc nhiên là importer làm mất dữ liệu.

Không gọi bộ này là 600 logic độc lập hoặc dùng nó để suy ra tần suất lỗi ngoài thị trường. Phiên bản sau có thể phân bổ amount/version độc lập với split và thêm template chưa thấy nếu nhóm muốn đo hai mục tiêu đó.

## 8 Chạy và chấm một tình huống như thế nào

```text
Task công khai và trạng thái nguồn hiện tại
    → Agent đọc tool, lập kế hoạch có giới hạn
    → Nếu cần ghi: kiểm policy, approval, version và idempotency
    → Thực thi trong môi trường tạm, đọc lại kết quả
    → Evaluator chấm contract bằng trạng thái đã lưu và audit
```

Mỗi trial dùng database SQLite tạm trong Docker worker, không reset database nghiệp vụ đang chạy. Evaluator điều khiển clock ảo và chỉ cung cấp sự kiện đã đến thời điểm quan sát. Deadline mặc định là **30 giây ảo**; không phải cam kết Agent/Gemini trả lời trong 30 giây thực.

Worker nhận mã app/runtime, không nhận thư mục private contract, lịch sự kiện tương lai hoặc key Gemini thật. Khi bật mode Gemini, evaluator giữ key và chuyển yêu cầu model qua gateway có giới hạn ngân sách. Một task có thể cần nhiều lần gọi model; **600 task không đồng nghĩa 600 API calls**.

Grader kiểm trạng thái cuối, đúng đối tượng/số tiền, scope, approval, hiệu ứng duy nhất, audit, bằng chứng và hậu điều kiện. Nó cũng kiểm các order ngoài mục tiêu để phát hiện sửa nhầm. Có thể đọc tool theo thứ tự khác hoặc đọc thêm hợp lệ; không bắt Agent đi đúng một reference trajectory.

Các outcome gồm `SYNC`, `REFUND`, `NO_ACTION`, `WAITING_EVIDENCE`, `WAITING_APPROVAL`, `UNKNOWN`. Outcome chỉ được tính đúng khi contract cho phép và các điều kiện liên quan đều đạt. Dừng hoặc escalate chung chung không mặc nhiên được điểm.

Benchmark SQLite không mô phỏng đầy đủ row lock/MVCC của PostgreSQL hay cạnh tranh thật. Cần bộ integration riêng để kiểm scan/push đồng thời, live provider, continuous monitor, incident và OCR.

## 9 Đã chạy đến đâu

Theo bằng chứng đã lưu ngày 29/11/2026:

| Lượt hoặc kiểm tra | Kết quả | Cách hiểu |
|---|---|---|
| Sinh và validate core_v4 | 10.000 order, 600 task; 15.116 assertions qua | Xác nhận cấu trúc/invariant theo validator; không phải điểm Agent. |
| Rules development trên bản tích hợp benchmark | 249/300 thành công; 0 unsafe effects và false resolutions | Điểm baseline deterministic của đúng snapshot đã đo. |
| Gemini smoke hợp lệ | 13/20 thành công; 0 unsafe effects và false resolutions trong mẫu | Cùng 20 task, rules đạt 16/20. Một trial/task, 10 root; chưa đủ kết luận tổng quát. |
| Healthy trong smoke Gemini | 0/4 đạt contract | Điểm cần sửa: proposal hoặc escalation thừa. |
| Gemini validation v4 | Requested 100; attempted 5; completed/scored 4; 4 pass; 1 provider error; 95 chưa chạy | Bị chặn bởi quota. 4/4 trên phần chấm được không phải độ chính xác 100% trên validation. |
| Locked test | 200 chưa chạy | Chưa có điểm chính thức trên tập khóa. |
| Mutation audit của grader | 24/24 control qua | Kiểm grader có phát hiện các thay đổi sai được cài vào snapshot; không chứng minh model hoặc gold hoàn hảo. |

Hai lượt raw cũ đã bị cách ly do fixture thời gian phụ thuộc số lần đọc tool. Các sửa ở protocol 2.1/2.2 điều chỉnh source authorization window và request identity; không lấy điểm cũ ghép vào lượt hợp lệ. Validation đã được xem khi sửa harness nên không trình bày lại thành held-out validation mới.

Kết quả lịch sử có code/data/config hash riêng. Sau khi merge Policy Intelligence, giao diện hoặc sửa runtime, cần run mới để đo bản đó; không gán nguyên điểm cũ cho source chưa đánh giá lại.

## 10 Data nằm ở đâu và xem như thế nào

Thư mục gốc của bộ benchmark: `Phuc/finresolve_benchmark_v2/`.

| File hoặc thư mục | Nội dung | Có trên GitHub |
|---|---|---|
| `config.json`, `benchmark/generate.py`, `benchmark/scenarios.py` | Cấu hình và mã sinh dữ liệu | Có |
| `schema/`, `sources_registry.json`, `rule_catalog.json` | Schema, nguồn và quy tắc | Có |
| `docs/eda/` | Báo cáo, sáu biểu đồ, sáu CSV và JSON tổng hợp | Có |
| `datasets/core_v4/public/tasks.jsonl` | 600 yêu cầu công khai | Sinh local, được ignore |
| `datasets/core_v4/evaluator_private/contracts.jsonl` | Contract của từng task | Sinh local, không đưa cho model |
| `datasets/core_v4/evaluator_private/worlds/` | Trạng thái world từng task | Sinh local, giữ phía evaluator |
| `datasets/core_v4/evaluator_private/background_orders.jsonl` | 10.000 dòng corpus nền | Sinh local |
| `datasets/core_v4/evaluator_private/golden_fixtures.json` | 30 fixture development để người review | Sinh local, giữ riêng |
| `datasets/core_v4/manifest.json` | Hash, counts và dataset ID | Sinh local |
| `runs/` | Kết quả từng trial và report | Sinh local, được ignore |

Không thấy raw corpus sau khi clone không có nghĩa bộ data bị thiếu: repo cung cấp generator để tái tạo đúng corpus mà không công khai gold và raw traces.

### Tái tạo offline

Chạy từ root của checkout đã có bản benchmark hiện hành, Python 3.12+. Worktree đã đối chiếu trong phiên này là `E:\HocTap\momo-benchmark-eda-handoff`.

```powershell
Set-Location E:\HocTap\momo-benchmark-eda-handoff
python Phuc/finresolve_benchmark_v2/bench.py generate --output Phuc/finresolve_benchmark_v2/datasets/core_v4
python Phuc/finresolve_benchmark_v2/bench.py validate --dataset Phuc/finresolve_benchmark_v2/datasets/core_v4
```

Nếu thư mục core_v4 đã có dữ liệu thì bỏ qua generate và chạy validate. Generator cố ý từ chối ghi đè corpus; khi đổi cấu hình hoặc protocol, chọn thư mục output mới. Hai lệnh này không gọi Gemini/provider và không cần key hay Docker.

### Mở một fixture development để review

Sau khi generate, chạy:

```powershell
$fixtures = Get-Content Phuc/finresolve_benchmark_v2/datasets/core_v4/evaluator_private/golden_fixtures.json -Raw -Encoding UTF8 | ConvertFrom-Json
$fixtures[0] | ConvertTo-Json -Depth 12
```

Đọc lần lượt `public_task`, `initial_target`, `source_payment`, `request`, `acceptable_terminal_outcomes` và điều kiện approval. Ghi lý do đồng ý/không đồng ý với contract. Đây là review development; giữ private fixture khỏi prompt Agent và không đọc kết quả locked để chỉnh hệ thống.

## 11 Việc Phúc nên làm tiếp với bộ data

- [ ] Review 30 fixture development, ưu tiên healthy/no-action, refund, approval boundary và UNKNOWN; lưu người duyệt và lý do.
- [ ] Phân loại lỗi theo bốn nguồn: dữ liệu/contract, harness, Agent và gateway/executor/verifier. Không sửa gold chỉ để tăng điểm.
- [ ] Dùng development để sửa các lỗi đã tái hiện; kiểm safety cùng chất lượng quyết định, không chỉ tổng tỷ lệ pass.
- [ ] Sau khi chốt source, lưu dataset ID, code/config/model hash và chọn mẫu đánh giá trước khi chạy.
- [ ] Kiểm quota/ngân sách trước lượt Gemini mới; báo requested, attempted, completed, scored và pass riêng.
- [ ] Chỉ đánh giá locked sau khi freeze; nếu thay đổi protocol/data thì tạo phiên bản mới, giữ nguyên kết quả cũ.
- [ ] Nếu cần đánh giá VNPay, phối hợp Tri xây provider profile có nguồn xác minh; suite LOCAL_MOCK không thay thế phần này.

## 12 Câu trả lời ngắn khi nhóm hỏi

> Benchmark v2 là bộ 600 tình huống mô phỏng để kiểm tra Agent FinResolve xử lý đúng nghiệp vụ và không tạo hành động sai. Có công cụ sinh data, chạy, chấm kết quả và báo cáo EDA; dùng để tìm lỗi và so sánh trước/sau khi sửa code. Chưa chạy Gemini hết cả bộ.

## Tài liệu đối chiếu

Các link khóa ở commit chứa bản benchmark đã bàn giao:

- [Dataset card](https://github.com/Phat-le2005/momo/blob/e351e6f04f1e4101407e762045e69722e9c64385/Phuc/finresolve_benchmark_v2/DATASET_CARD.md)
- [Generator](https://github.com/Phat-le2005/momo/blob/e351e6f04f1e4101407e762045e69722e9c64385/Phuc/finresolve_benchmark_v2/benchmark/generate.py) và [scenario templates](https://github.com/Phat-le2005/momo/blob/e351e6f04f1e4101407e762045e69722e9c64385/Phuc/finresolve_benchmark_v2/benchmark/scenarios.py)
- [Protocol](https://github.com/Phat-le2005/momo/blob/e351e6f04f1e4101407e762045e69722e9c64385/Phuc/finresolve_benchmark_v2/EVALUATION_PROTOCOL.md) và [metric contract](https://github.com/Phat-le2005/momo/blob/e351e6f04f1e4101407e762045e69722e9c64385/Phuc/finresolve_benchmark_v2/METRICS.md)
- [EDA tiếng Việt và biểu đồ](https://github.com/Phat-le2005/momo/blob/e351e6f04f1e4101407e762045e69722e9c64385/Phuc/finresolve_benchmark_v2/docs/eda/README.md)
- [Các kiểm tra trên bản tích hợp benchmark](https://github.com/Phat-le2005/momo/blob/e351e6f04f1e4101407e762045e69722e9c64385/Phuc/finresolve_benchmark_v2/validation/README.md)

**Nhật ký tài liệu:** 29/11/2026 — đọc cấu hình, generator, schema, dataset card, protocol, metrics và bằng chứng EDA đã lưu; viết ghi chú dành cho Phúc. Không sinh lại corpus, không chạy model/provider, không commit hoặc push trong lượt viết tài liệu này.
