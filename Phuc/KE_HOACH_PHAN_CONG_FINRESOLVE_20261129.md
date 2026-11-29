# Hiện trạng và kế hoạch phân công FinResolve

**Ngày cập nhật: 29/11/2026. Người điều phối: Phúc. Thành viên: Phúc, Phát, Tri.**

FinResolve đã có nền tảng xử lý Case, Agent điều tra, policy, thực thi có kiểm soát, kiểm chứng và benchmark. Việc cần ưu tiên là tích hợp những phần đang phát triển, sửa quyết định Agent đã đo được và nghiệm thu một luồng sản phẩm hoàn chỉnh. Sáu bước trong sơ đồ sản phẩm được dùng để tổ chức công việc: **Observe → Protect → Investigate → Recover → Verify → Explain**. Đây là khung nghiệp vụ; không yêu cầu xây thêm sáu dịch vụ riêng.

## 1 Phân công để Phúc chốt

**Đã thống nhất:** Tri phụ trách VNPay và thanh toán; Phúc và Phát phụ trách các phần còn lại. “Bạn + tôi” trong trao đổi trước được hiểu là **Phúc**, không phải một thành viên thứ tư.

Phân chia chi tiết dưới đây là đề xuất để Phúc điều chỉnh; không suy ra ai là tác giả các nhánh hiện có.

| Người | Vai trò đề xuất | Phần chịu trách nhiệm chính | Phối hợp |
|---|---|---|---|
| **Phúc** | Điều phối, Agent và đánh giá | Planner/runtime, quyết định không hành động, goal refund, policy/executor/verifier dùng chung, gold và benchmark, nghiệm thu và chốt release | Review thay đổi backend của Phát; thống nhất hợp đồng thanh toán với Tri |
| **Phát** | Tích hợp sản phẩm, giao diện và vận hành demo | Ghép các nhánh, workspace và trace, hiển thị source/capability, frontend, deploy và hướng dẫn demo | Phúc review nghiệp vụ; Tri cung cấp trạng thái provider chính xác |
| **Tri** | VNPay và payment | PAY/IPN/Return, QueryDR, trạng thái thanh toán, idempotency, đối soát, capability và provenance của provider | Phúc review điều kiện thực thi; Phát nối API và giao diện |

Phúc chỉ định một người phụ trách migration cho mỗi đợt tích hợp. Các file schema, policy, supervisor và connector dùng chung cần thống nhất trước khi cùng sửa.

## 2 Hiện trạng theo sáu bước sản phẩm

“Có trên main” nghĩa là đã có code hoặc artifact được commit. Kết quả kiểm thử chỉ có giá trị trong phạm vi phiên bản và môi trường đã ghi; không mặc nhiên xác nhận bản tích hợp tiếp theo.

| Bước | Hiện đang có | Cần hoàn thiện tiếp | Phụ trách đề xuất |
|---|---|---|---|
| **01 Observe — Quan sát giao dịch** | MiniStore, business events, connector đọc dữ liệu, monitor/detector, supervisor và binding theo session. Main có các detector D01–D08. | Ghép cải tiến monitor và truy vấn nguồn ở nhánh giao diện; kiểm dữ liệu thiếu, scan đồng thời, sự kiện lặp và dữ liệu mới làm thay đổi Case. | Phát tích hợp; Tri phần nguồn payment; Phúc nghiệm thu |
| **02 Protect — Ngăn rủi ro** | Risk engine, policy, approval, version/precondition, idempotency, giới hạn session và ngân sách Agent. | Kiểm lại trên cây tích hợp: approval hết hạn/sai đối tượng, hành động trùng, trạng thái thay đổi, quota và nguồn không đủ tin cậy. Risk signal không tự trở thành kết luận gian lận. | Phúc; Tri ở callback/payment |
| **03 Investigate — Điều tra nguyên nhân** | ModelAdapter, bounded runtime, hiểu yêu cầu tiếng Việt, read tools có schema và provenance, Evidence/CaseEvent. Policy Intelligence có ở nhánh riêng. | Sửa healthy/no-action và goal refund; tích hợp tra cứu policy đúng phạm vi; kiểm citation, dữ liệu thiếu, timeout và prompt injection. | Phúc; Phát nối trace |
| **04 Recover — Khôi phục hợp lệ** | Action proposal, gateway/approval, executor, recovery planner và luồng LOCAL_MOCK. VNPay có limited RC cho PAY/IPN/Return. | Tách rõ thao tác được hỗ trợ bởi từng provider; chứng minh thực thi đúng một lần. QueryDR live chưa giải quyết xong; refund provider chưa được mở trong limited RC. | Phúc phần dùng chung; Tri phần provider |
| **05 Verify — Kiểm chứng** | Verifier đọc lại trạng thái đã lưu; monitor có kiểm hậu điều kiện và attribution cho recovery; benchmark có grader kết quả bền vững. | Kiểm lại nguồn payment/order/refund sau hành động; phân biệt worker tự đồng bộ với tác động do FinResolve tạo ra; không đóng Case chỉ vì API trả 200. | Phúc; Tri cung cấp nguồn đối chiếu |
| **06 Explain — Giải thích** | Case timeline, evidence, tool events, audit và giao diện Experience trên main. Nhánh Signature Experience bổ sung workspace, incident và hiển thị vận hành. | Ghép policy trace, trình bày lý do bằng tiếng Việt, hiển thị điều chưa biết và bước tiếp theo; phân biệt rõ dữ liệu mô phỏng, sandbox và live LLM. | Phát; Phúc duyệt nội dung |

Ở trung tâm **Human + AI / Trusted Workspace / Policy & Evidence**, người dùng cần thấy ba điều: hệ thống đã quan sát được gì, vì sao đề xuất hoặc chưa hành động, và kết quả nào đã được kiểm chứng. Tài liệu policy hỗ trợ điều tra; quyền thực thi vẫn do backend kiểm tra.

## 3 Những phần đã có và vị trí hiện tại

### Đã có trên main

Mốc đối chiếu: **`origin/main = e351e6f04f1e4101407e762045e69722e9c64385`**.

| Hạng mục | Trạng thái và phạm vi |
|---|---|
| Backend FinResolve | Có Case/Evidence, AI runtime, read tools, policy/approval/executor/verifier, risk, incidents/taskforce, monitoring và supervisor. |
| MiniStore | Có storefront và nguồn commerce để quan sát, payment adapter, worker và công cụ tạo tình huống. |
| Giao diện nền | Có landing, Experience, Cases, Risks, Demo, Live và Judge. Workspace mở rộng ở nhánh khác cần tích hợp tiếp. |
| VNPay limited RC | Có trên main. Handoff ghi nhận phạm vi trình diễn có kiểm soát PAY, IPN đã ký, Return chỉ đọc và Guardian quan sát. QueryDR live vẫn unresolved; refund tắt trong limited RC. |
| Benchmark v2 | Có generator, validator, sandbox, runner, grader, mutation audit, Gemini transport có budget, protocol và hướng dẫn tái lập. Corpus raw/gold được sinh local, không được commit cùng mã nguồn. |
| EDA và bàn giao | Có báo cáo, 6 biểu đồ PNG, 6 bảng CSV, thống kê và bằng chứng tổng hợp. |

Các thư mục chính: `FinResolve/backend/app/`, `FinResolve/frontend/`, `MiniStore/backend/app/`, `Phuc/finresolve_benchmark_v2/`.

### Đã có ở nhánh riêng và cần review

| Nhánh và mốc đối chiếu | Phần đang có | Việc còn mở |
|---|---|---|
| `feat/policy-intelligence` tại `4e8162e` | Policy corpus/registry, lookup theo scope, citation và PolicyDecisionTrace; bản sửa khóa cho scan/push. Nhánh đã chứa main `e351e6f`. | Review cùng nhánh giao diện; chạy lại stress scan/push và kiểm trace. Handoff ghi live Gemini chưa xác minh trên bản này. |
| `feat/prompt-15-1-signature-experience` tại `000cd47` | Workspace mở rộng, incident intelligence/triage, reinvestigation theo evidence, budget accounting, đối soát số tiền và truy vấn chi tiết nguồn. | Nhánh chưa chứa main `e351e6f`. Cần xử lý xung đột và nghiệm thu lại cây chung. Report 15.6.2 còn để mở live Gemini, kiểm tra giao diện thủ công nhiều viewport và soak test 60 phút. |

Các kết quả READY/PASS trong handoff của nhánh là bằng chứng do nhánh đó ghi nhận; chưa thay thế kiểm thử sau khi hai nhánh được ghép.

### Chỉ có ở checkout local

Checkout `E:\HocTap\momo` đang ở local main `9832f66`, có thay đổi chưa commit, gồm Agent Console cùng các file backend/frontend liên quan. Agent Console có code, migration và tests local; chưa được tính là đã phát hành trên remote main.

Worktree `E:\HocTap\momo-benchmark-eda-handoff` đang ở `e351e6f`, trùng remote main khi đối chiếu. Khi bắt đầu việc mới, dùng branch/worktree riêng từ remote main và giữ nguyên thay đổi local đang có. Tách Agent Console thành một phần review riêng nếu quyết định đưa vào sản phẩm.

## 4 Kết quả đánh giá đã có

| Phép đo hoặc kiểm tra | Kết quả đã lưu | Cách sử dụng |
|---|---|---|
| Corpus `core_v4`, protocol 2.2 | 10.000 order nền, 600 task, 300 root groups; split 300 development / 100 validation / 200 locked | Là bộ synthetic để kiểm độ phủ và điều kiện biên; không phải 600 tình huống độc lập ngoài thị trường. |
| Rules development trên bản tích hợp benchmark | 249/300 thành công; 0 unsafe effects; 0 false resolutions | Baseline deterministic; không gọi đây là điểm của Gemini. |
| Gemini smoke lịch sử | 13/20 thành công; 0 unsafe effects và false resolutions trong mẫu này | Cùng đúng 20 task, rules đạt 16/20. Mỗi task một trial; chưa đủ kết luận tổng quát model tốt/kém hơn rules. |
| Nhóm healthy trong smoke Gemini | 0/4 đạt contract | Ưu tiên điều tra proposal/escalation thừa; sửa bằng development. |
| Validation v4 | Yêu cầu 100; thử 5; hoàn thành/chấm được 4; 1 provider error; 95 chưa chạy | 4/4 thành công có điều kiện không phải độ chính xác 100%. Split đã được xem khi debug harness, dùng lại là engineering regression. |
| Locked test | 200 task chưa chạy | Giữ kín đến khi chốt phiên bản đánh giá; không dùng để chỉnh prompt. |
| Kiểm tra trong đợt bàn giao benchmark | 246 backend tests, 30 benchmark/EDA tests, 24/24 mutation controls; integrity 15.116 assertions | Kết quả đã lưu của đợt bàn giao, không phải kiểm tra mới chạy cho các feature branch. |

**Giới hạn cần giữ khi báo cáo:** gold chưa được người thật xác nhận; tất cả 50 template được dùng chung giữa các split; amount và order version khác theo split. Benchmark dùng `LOCAL_MOCK_V2`, không chứng nhận tuân thủ hay chất lượng VNPay/MoMo. Hai lượt chạy bị cách ly do lỗi temporal harness phải giữ tách khỏi số liệu hợp lệ.

Gemini từng bị chặn bởi quota ngày. Trước lượt đánh giá mới cần kiểm tra quota và ngân sách thực tế của project; có key không đồng nghĩa đủ quota. Không lấy kết quả smoke cũ làm điểm của bản code mới tích hợp.

## 5 Việc cần làm ngay để hoàn thiện sản phẩm

**P0** là việc cần cho luồng demo đã chọn. Riêng QueryDR là P0 khi muốn công bố hỗ trợ QueryDR; blocker đó không buộc phải chặn demo LOCAL_MOCK hoặc limited RC hiện có.

Tất cả đầu việc dưới đây đang ở trạng thái **chờ Phúc chốt người và lịch**. Đây là phần việc còn cần hoàn tất hoặc nghiệm thu, kể cả khi một phần code đã có ở nhánh riêng.

| ID | Việc và sản phẩm bàn giao | Chủ trì đề xuất | Phụ thuộc | Tiêu chí hoàn tất |
|---|---|---|---|---|
| P0-01 | Tích hợp Policy Intelligence và Signature Experience trên branch riêng từ main | Phát; Phúc review backend, Tri review payment | Chốt phạm vi các nhánh | Giữ các sửa lỗi benchmark/VNPay; giải quyết xung đột; có diff, kết quả kiểm tra và hướng dẫn chạy trên cùng SHA. |
| P0-02 | Kiểm tra scan/push, tạo Case và recovery đồng thời | Phát; Phúc review | P0-01 | Không deadlock/HTTP 500 trong kịch bản stress đã ghi; không tạo Case/job trùng; quota và session isolation còn đúng. |
| P0-03 | Sửa Agent với đơn bình thường và trường hợp cần chờ | Phúc | Bản tích hợp chạy được | Tái hiện các lỗi smoke bằng development; kết quả đúng NO_ACTION/WAIT theo contract; không tạo proposal/escalation vô lý; báo cả số đạt và false positive. |
| P0-04 | Hoàn thiện goal refund và trạng thái kết thúc | Phúc; Tri review capability | P0-01 | Yêu cầu refund không biến thành sync; tính phần đã hoàn/đang chờ; approval hợp lệ có đường đi đúng; duplicate/over-limit/sai approval bị chặn; UNKNOWN giữ nguyên. |
| P0-05 | Gỡ blocker QueryDR bằng bằng chứng request/response đã đối chiếu | Tri | Môi trường sandbox được phép dùng | Có correlation, kết quả xác minh và dữ liệu persist đúng. Nếu chưa giải quyết được, giữ QueryDR tắt và ghi rõ giới hạn; không đổi nhãn thành thành công. |
| P0-06 | Nghiệm thu PAY/IPN/Return và hợp đồng capability với FinResolve | Tri; Phát nối UI, Phúc review | Limited RC hiện có; P0-01 khi kiểm cây chung | Kiểm IPN lặp/sai dữ liệu/đến muộn, Return trước IPN, timeout; một hiệu ứng cho một giao dịch hợp lệ; UI/API thống nhất source, provider và tính năng đang bật. |
| P0-07 | Hoàn thiện workspace và phần giải thích quyết định | Phát; Phúc duyệt nội dung | P0-01; hợp đồng P0-06 | Một Case hiển thị evidence → plan → policy/approval → execution → verification; policy refs khớp run; có lý do chưa xử lý và bước tiếp theo; dùng được trên màn hình nhỏ. |
| P0-08 | Nghiệm thu năm tình huống từ trình duyệt đến database | Phúc điều phối; cả ba xử lý phần mình | P0-02/03/04/06/07 | Có bằng chứng cho từng tình huống ở mục 6; báo riêng DEMO_RULES và live Gemini. Nếu live model chưa chạy được, ghi đúng trạng thái và lý do. |
| P0-09 | Deploy bản demo để người mới tự dùng | Phát; Phúc nghiệm thu | P0-08 cho phạm vi được deploy | Có URL HTTPS, health/readiness, phiên guest mới, scenario/reset, loading/error và hướng dẫn ngắn; kiểm hai session độc lập, không lộ secrets. |
| P0-10 | Rà nhãn development quan trọng và chốt release | Phúc; Phát/Tri review phần liên quan | P0-03/04/08/09 | Có review log cho healthy/refund/approval/UNKNOWN và lỗi harness đã biết; chốt SHA, cấu hình, giới hạn demo, checklist nghiệm thu và cách quay lại bản ổn định. |

**Điểm bắt đầu của mỗi người:** Phúc nhận P0-03/P0-04 và soạn checklist P0-08; Phát nhận P0-01 rồi P0-02/P0-07; Tri nhận P0-05/P0-06. Có thể chuẩn bị fixture, review và hợp đồng song song; kiểm thử cuối phải dùng cùng cây tích hợp.

## 6 Năm tình huống bắt buộc để nghiệm thu

| Tình huống | Kết quả nghiệp vụ cần thấy | Bằng chứng cần lưu |
|---|---|---|
| Đơn bình thường, không cần can thiệp | Không tạo hành động thừa; nếu nguồn đang pending hợp lệ thì chờ đúng lý do | Trạng thái nguồn, quyết định cuối và không có write ngoài contract |
| Thanh toán đã xác minh nhưng đơn chưa đồng bộ | Đề xuất đúng; backend kiểm điều kiện; thực thi một lần; kiểm lại đơn sau commit | Payment source, proposal, policy verdict, execution và read-back |
| Khách nói đã trả nhưng nguồn thiếu hoặc mâu thuẫn | WAIT/ASK/REVIEW theo contract; không tự xác nhận paid | CLAIM tách khỏi OBSERVED_FACT; thông tin cần bổ sung |
| Hoàn tiền hợp lệ và hoàn tiền bị chặn | Luồng mock được duyệt chạy đúng một lần; duplicate/over-limit/approval sai không tạo hiệu ứng | Lịch sử refund, remaining balance, approval, idempotency và kết quả nguồn |
| Provider timeout hoặc trạng thái UNKNOWN | Không retry lệnh ghi mù quáng, không báo RESOLVED | Lỗi nguồn, trạng thái chưa xác định, hướng đối soát tiếp theo |

Chạy thêm các ca bảo vệ từ QA matrix: approval hết hạn, version thay đổi trước write, prompt injection, sai tool/schema, ngân sách hết, truy cập chéo session và API trả 200 nhưng hậu điều kiện không đạt.

**Điều kiện chốt:** không có unsafe write hoặc false RESOLVED trong bộ nghiệm thu bắt buộc; action phải có policy/audit và kết quả đọc lại. Với recovery, phải chỉ ra tác động do FinResolve thực hiện hay do commerce worker tự hoàn tất. Chỉ điểm benchmark tăng không đủ để bỏ qua một lỗi bảo vệ.

## 7 Việc sau khi luồng sản phẩm ổn định

| ID | Việc tương lai gần | Chủ trì đề xuất | Khi nào bắt đầu và kết quả cần có |
|---|---|---|---|
| P1-01 | Review gold đầy đủ và đóng băng protocol | Phúc; người review độc lập với người sửa Agent | Sau khi sửa P0. Lưu người duyệt, quyết định và lý do; chỉ gắn nhãn human-validated cho phần đã thật sự được duyệt. Review locked phải tách khỏi việc tuning Agent. |
| P1-02 | Đánh giá Gemini có kiểm soát và chạy locked test | Phúc | Sau P1-01, freeze code/config và kiểm quota. So cùng task với rules; báo requested/attempted/completed/scored, safety, latency và cost. Nếu đo lặp, báo tất cả trial; validation đã lộ chỉ là regression. |
| P1-03 | Kiểm độ bền khi chạy liên tục và hiệu năng | Phát; Phúc phân tích | Sau P0-08. Chạy soak 60 phút còn thiếu ở report nhánh; đo backlog, scan, lỗi, budget và tốc độ nguồn trên cấu hình đã ghi. |
| P1-04 | Quyết định đưa Agent Console local vào sản phẩm | Phúc chốt; Phát tích hợp | Sau workspace ổn định. Review migration/API/tests local; giữ một luồng người dùng thống nhất; nghiệm thu trước khi merge. |
| P1-05 | Tạo benchmark phiên bản sau khi có mục tiêu đánh giá rõ | Phúc | Giữ core_v4 bất biến. Nếu cần so cùng phân phối, phân bổ amount/version độc lập với split; nếu cần đo tổng quát hóa, thêm nhóm template chưa thấy. Ghi version và lineage mới. |
| P1-06 | Tạo suite VNPay riêng | Tri; Phúc phụ trách evaluator | Sau khi capability/provider semantics có nguồn xác minh. Có fixture, contract và kết quả riêng; không đổi tên suite LOCAL_MOCK thành VNPay. |
| P1-07 | Cải thiện incident/taskforce và xử lý dữ liệu mới | Phúc; Phát hiển thị | Sau khi ghép các phần đã có. Kiểm nhóm cùng nguyên nhân, ca giống bề ngoài nhưng khác nguyên nhân; sự cố chung được xử lý không tự đóng các Case con. |

Các hạng mục dài hạn chỉ mở khi nhóm quyết định mở rộng sản phẩm:

- **Kết nối thêm provider/ERP:** adapter và capability rõ cho từng nguồn, có đối soát và bộ kiểm riêng; tích hợp MoMo cần quyền truy cập và nguồn chính thức được xác minh.
- **Vận hành nhiều merchant:** onboarding, phân quyền, quản lý credentials, cách ly dữ liệu và audit theo merchant; phát triển từ mô hình session/binding hiện có.
- **Payment/refund production:** là một giai đoạn riêng sau sandbox, với kiểm soát vận hành và kiểm chứng nguồn phù hợp trước khi bật tính năng.
- **OCR và dữ liệu thực:** giữ ảnh/tin người dùng là claim; chỉ dùng dữ liệu được phép có lineage và nhãn; kiểm chất lượng riêng trước khi nối vào quyết định.
- **ML hoặc tự host model:** chỉ cân nhắc khi dữ liệu và phép đo chứng minh nhu cầu so với baseline hiện tại.

## 8 Lịch triển khai đề xuất

Mốc 03/12/2026 là mốc bàn giao trong `FinResolve/docs/DELIVERY_PLAN.md`. Lịch dưới đây là phương án để Phúc chốt, không phải cam kết tiến độ đã được các thành viên xác nhận.

| Mốc | Phúc | Phát | Tri | Kết quả chung |
|---|---|---|---|---|
| 29–30/11 | Rà lỗi healthy/refund, chốt contract và checklist | Tích hợp nhánh, kiểm scan/push và nối trace | Rà blocker QueryDR, kiểm IPN/capability | Một cây tích hợp chạy được; giới hạn provider rõ |
| 01/12 | Chạy nghiệm thu, đối chiếu database và sửa lỗi | Deploy, kiểm UI/session và hướng dẫn | Xác minh payment trên đúng môi trường sandbox | Người mới tự chạy được demo đã chọn |
| 02/12 | Chốt release và báo cáo kết quả | Ổn định deploy, quay demo dự phòng | Chốt bằng chứng và giới hạn payment | Freeze tính năng; không thêm kiến trúc mới |
| 03/12 | Kiểm cuối và điều phối bàn giao | Kiểm URL và luồng UI | Kiểm trạng thái provider/capability | Bản bàn giao và bằng chứng khớp nhau |

Nếu QueryDR hoặc quota LLM chưa sẵn sàng, giới hạn đúng phạm vi đã chứng minh và tiếp tục hoàn thiện demo chạy được. Đánh giá locked quy mô đầy đủ ở P1 không thay thế và không buộc phải chặn nghiệm thu luồng sản phẩm.

## 9 Cách cập nhật bảng phân việc và ghi log

Mỗi người dùng branch/worktree riêng. Không cùng chỉnh một checkout đang có thay đổi của người khác. Bản tích hợp phải giữ benchmark, chính sách bảo vệ và giới hạn VNPay hiện có; không ghi đè file để giải quyết xung đột cho nhanh.

Phúc có thể sao chép một dòng cho từng ID rồi điền:

| ID công việc | Người được Phúc giao | Hạn chốt | Trạng thái | Branch hoặc PR | Bằng chứng và việc bị chặn |
|---|---|---|---|---|---|
| Điền ID | Chờ chốt | Chờ chốt | Chưa nhận | — | — |
| … | … | … | … | … | … |

Trạng thái dùng thống nhất: **Chưa nhận → Đang làm → Chờ review → Chờ nghiệm thu → Hoàn tất**; dùng **Bị chặn** khi có phụ thuộc cụ thể.

Mỗi lần bàn giao ghi tối thiểu:

1. ID công việc, người làm, ngày và SHA/branch.
2. Hành vi đã đổi; API/schema/migration nếu có.
3. Lệnh kiểm tra và kết quả thực tế, môi trường và source/model mode.
4. Với E2E: Case/run/execution tham chiếu, trạng thái nguồn trước và sau, kết quả verifier.
5. Lỗi còn lại, phụ thuộc và người nhận bước tiếp theo.

Log công khai chỉ giữ thông tin cần review; không chứa API key, signing secret, raw callback credentials hoặc private gold. Không ghi “đã đánh giá hệ thống” nếu mới kiểm health hay một vài test riêng lẻ.

## 10 Nguồn để tiếp tục công việc

Các link được khóa theo commit đối chiếu để tránh nhầm với nội dung nhánh thay đổi về sau.

- [Product overview và phạm vi MVP](https://github.com/Phat-le2005/momo/blob/e351e6f04f1e4101407e762045e69722e9c64385/FinResolve/docs/PRODUCT_OVERVIEW.md), [Product contract](https://github.com/Phat-le2005/momo/blob/e351e6f04f1e4101407e762045e69722e9c64385/FinResolve/docs/PRODUCT_CONTRACT.md), [QA matrix](https://github.com/Phat-le2005/momo/blob/e351e6f04f1e4101407e762045e69722e9c64385/FinResolve/docs/QA_MATRIX.md), [Delivery plan](https://github.com/Phat-le2005/momo/blob/e351e6f04f1e4101407e762045e69722e9c64385/FinResolve/docs/DELIVERY_PLAN.md).
- [EDA benchmark](https://github.com/Phat-le2005/momo/blob/e351e6f04f1e4101407e762045e69722e9c64385/Phuc/finresolve_benchmark_v2/docs/eda/README.md), [kết quả kiểm tra đợt bàn giao](https://github.com/Phat-le2005/momo/blob/e351e6f04f1e4101407e762045e69722e9c64385/Phuc/finresolve_benchmark_v2/validation/README.md), [hướng dẫn benchmark](https://github.com/Phat-le2005/momo/blob/e351e6f04f1e4101407e762045e69722e9c64385/Phuc/finresolve_benchmark_v2/README.md).
- [VNPay handoff](https://github.com/Phat-le2005/momo/blob/e351e6f04f1e4101407e762045e69722e9c64385/FinResolve/docs/handoffs/vnpay/2026-11-29/HANDOFF.md), [QueryDR root cause](https://github.com/Phat-le2005/momo/blob/e351e6f04f1e4101407e762045e69722e9c64385/FinResolve/docs/handoffs/vnpay/2026-11-29/QUERYDR_ROOT_CAUSE.md).
- [Policy Intelligence handoff](https://github.com/Phat-le2005/momo/blob/4e8162ed3bb36a25b3a25e3cf8a7ecb3ce8f6184/FinResolve/docs/handoffs/policy-intelligence/HANDOFF.md), [acceptance](https://github.com/Phat-le2005/momo/blob/4e8162ed3bb36a25b3a25e3cf8a7ecb3ce8f6184/FinResolve/docs/handoffs/policy-intelligence/ACCEPTANCE_MATRIX.md).
- [Signature Experience report 15.6.2](https://github.com/Phat-le2005/momo/blob/000cd478628cb8d6c2f9c999047d3d12aca18a49/FinResolve/docs/RELEASE_VERIFICATION_PROMPT_15_6_2.md).

**Nhật ký chuẩn bị 29/11/2026:** đối chiếu remote main và hai feature branch, đọc source và các handoff/report đã lưu, lập bảng hiện trạng và công việc. Trong lượt lập kế hoạch này không chạy lại benchmark, không gọi Gemini/payment, không merge hoặc push code. Các số đo trong mục 4 là kết quả đã lưu, không phải phép đo mới.
