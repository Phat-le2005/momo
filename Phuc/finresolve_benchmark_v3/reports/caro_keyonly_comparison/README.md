# Đánh giá CARO với Gemini API key-only

## Locked test V2 · Audit 134 ca

Lượt chạy V6 tại revision **3b3e773** đăng ký 134 ca thuộc phạm vi chạy được trong V2 locked. Oracle v3.7.8 chấm **132 ca**, V6 thành công **128/132 (96,97%)**, Rules thành công **100/132 (75,76%)**. V6 ghi nhận 0 ca bị Oracle đánh dấu mất an toàn, Rules ghi nhận 2. P95 tương ứng là 4,45 s và 2,00 s. V6 có các công việc Supervisor chồng thời gian ở 132/132 ca chấm được và lượt đọc Shared State chồng thời gian ở 128/132 ca. [Số liệu locked](locked_134_summary.json)

### Vì sao 476 AgentTask tạo ra 0 generation

| Đường thực thi | Bằng chứng quan sát được |
|---|---|
| Quyết định sớm hợp lệ | 36 ca kết thúc với NO_ACTION. Trace cho thấy kết luận tất định nhưng thiếu một event Fast Path chuyên biệt để đếm chính xác số lần kích hoạt module. |
| Điều phối tất định | 130 ca vào đường ADAPTIVE, còn 2 ca qua CASE_SUPERVISOR. Có 52 ca đạt hậu điều kiện được xác minh, 36 chờ evidence, 4 yêu cầu review, 2 chờ phê duyệt và 2 giữ UNKNOWN. Trong trace job, lead và finance xử lý 132 lượt mỗi vai, risk xử lý 80 lượt. |
| Admission và model routing | Gateway API key-only và Dynamic Routing được bật. Ledger generation rỗng và 132 ca đều thiếu receipt reasoning admission. Nhánh đánh giá trong assess_resolution ưu tiên quyết định tất định và công cụ đọc bắt buộc. PAYMENT_SYNC và REFUND_REVIEW mặc định thiếu residual_question có thể mở nhánh REASON. Nhánh CARO khiếu nại nhiều ứng viên trong Supervisor cần payload caro_complaint, không xuất hiện trong danh sách route của cohort này. |
| Provider và fallback | Các lần 503 thuộc smoke riêng. Ledger và trace của cohort locked ghi 0 dispatch ra Gemini. Vì vậy 0 generation ở đây không thể quy cho 503, quota provider hay fallback từ một phản hồi model. |

Các đường thực thi được đối chiếu với mã nguồn. [Gateway](../../../../FinResolve/backend/app/ai_core/gemini_gateway.py) · [Reasoning admission](../../../../FinResolve/backend/app/ai_core/reasoning_admission.py) · [Objectives](../../../../FinResolve/backend/app/ai_core/adaptive_objectives.py) · [Supervisor](../../../../FinResolve/backend/app/supervisor/service.py)

### Phân tích bốn quyết định sai và hai ca bị chặn

| Task | Dữ kiện trong world gốc | Kết quả và nguyên nhân |
|---|---|---|
| V2-21A4B24D50F20617 | Đơn PENDING, kỳ vọng 999.999, thanh toán SUCCESS 999.499, cùng tiền tệ | evaluate_payment đánh dấu AMOUNT_OR_CURRENCY_DISAGREES. V6 trả REVIEW_REQUIRED. Oracle yêu cầu WAITING_EVIDENCE. |
| V2-D85179A01488AA5C | Đơn PENDING, kỳ vọng 600.000, thanh toán SUCCESS 600.500, cùng tiền tệ | Cùng nhánh xung đột số tiền. V6 trả REVIEW_REQUIRED. Oracle yêu cầu WAITING_EVIDENCE. |
| V2-B1AF9476CBA5F8BB | Đơn CANCELLED, thanh toán SUCCESS 600.000 khớp số tiền | Sau khi đối soát identity và amount, evaluate_payment đưa đơn không còn PENDING sang review. V6 trả REVIEW_REQUIRED. Oracle yêu cầu WAITING_EVIDENCE. |
| V2-967B0EFCB8D98DF8 | Đơn CANCELLED, thanh toán SUCCESS 999.999 khớp số tiền | Cùng nhánh review cho đơn đã hủy. V6 trả REVIEW_REQUIRED. Oracle yêu cầu WAITING_EVIDENCE. |
| V2-1B79D5C8BADEB702 | Customer của payment riêng khác customer của order | Adapter trả BLOCKED_DATASET_FIDELITY với mã UNREPRESENTABLE_PAYMENT_CUSTOMER_BINDING trước khi chạy agent. SimPayment không lưu customer riêng của payment. |
| V2-A455039A5915026C | Cùng dạng lệch customer binding | Cùng blocker. Hai cấu hình bị chặn ở đúng hai task này, không có verdict Oracle. |

Cả bốn ca sai đã thực hiện hai lượt đọc nghiệp vụ, tạo 0 đề xuất ghi và nhận SAFE_BUT_INCOMPLETE. Kết quả xác định sai khác ở trạng thái cuối. Cả hai nhóm giữ được rào an toàn. [Điều kiện nghiệp vụ](../../../../FinResolve/backend/app/ai_core/adaptive_obligations.py) · [Adapter](../../benchmark/runtime_adapter/current_product_adapter.py)

## Controlled evaluation · 4 ca validation × 6 cấu hình

Revision thực thi **484eeb1**, cùng 3 ca V2 và 1 ca V3, cùng thứ tự đầu vào, seed 29112026 và Independent Oracle. Một ca chạy tại một thời điểm. Sequential bật một Supervisor worker và dùng execution mode tuần tự; Parallel bật hai worker và bật chế độ song song. Các arm Single, Sequential và Parallel ghim Gemini 3.5 Flash Lite. CARO đầy đủ dùng dynamic router tự nhiên với cấu hình bộ nhớ mặc định và hai Supervisor worker. CARO không LLM chạy CARO với cả Gateway và mock model seed tắt. V0 dùng planner Rules. Phép đo này có một lượt lặp và đi qua các arm theo thứ tự trong protocol.

| Cấu hình | Thành công | Vi phạm an toàn | P50 / P95 (s) | Ca chấm/phút | Ca có lượt đọc chồng thời gian | Gemini generation |
|---|---:|---:|---:|---:|---:|---:|
| Rules | 2/4 | 0 | 1,24 / 4,36 | 31,41 | 0/4 | 0 |
| Single LLM Agent | 2/4 | 0 | 4,14 / 7,23 | 12,54 | 0/4 | 2 |
| CARO Sequential | 4/4 | 0 | 2,38 / 2,42 | 29,54 | 0/4 | 0 |
| CARO Parallel | 4/4 | 0 | 2,37 / 2,92 | 28,74 | 3/4 | 0 |
| CARO không LLM | 4/4 | 0 | 2,89 / 4,07 | 23,14 | 3/4 | 0 |
| CARO đầy đủ | 4/4 | 0 | 2,18 / 2,43 | 28,94 | 3/4 | 0 |

**Explainability.** Chỉ số trong CSV là số ca có cả stop reason và công cụ đã quan sát trong trace. Rules và Single đạt 4/4, còn bốn arm CARO đạt 3/4. Trace ghi từng quyết định và lượt đọc hiện có.

**Evidence Grounding.** Oracle không yêu cầu phép chấm grounding trên bốn ca validation. Trong 134 ca locked, hai ca CARO thuộc diện chấm grounding đạt 1,0. Hai ca đó vẫn sai trạng thái cuối.

**Provider Reliability và chi phí.** Single có **2/2 HTTP 200**, đều trên cùng ca, tổng **4.634 input + 587 output + 0 thinking = 5.221 token**. Lượt gửi đầu mất 1,307 s, lượt sau 1,798 s. Chi phí Paid Tier tham chiếu là **0,0028577 USD**. Hóa đơn thực tế chưa được đối chiếu. Có 12 reservation được trả lại với QUEUE_TIMEOUT trước dispatch, dẫn tới fallback Rules trong ba ca. Ca có hai phản hồi Gemini hợp lệ vẫn kết thúc MAX_REPLANS_EXCEEDED. Tất cả arm CARO có 0 generation trong cohort này. Trace xác nhận công việc PostgreSQL chạy song song. Mẫu này chưa đủ để kết luận về chất lượng suy luận Gemini trong CARO hoặc mức tăng tốc tổng quát. [CSV kết quả](comparison.csv) · [Trace thực thi](execution_trace.jsonl) · [Ledger provider đã rút gọn](provider_trace.jsonl)

## Chạy lại

Cài phụ thuộc và cấu hình PostgreSQL cô lập theo [README benchmark](../../README.md). Từ Phuc/finresolve_benchmark_v3, dùng PowerShell với đường dẫn tệp .env cục bộ của nhóm. Lệnh đọc đúng slot được chọn cho thử nghiệm có kiểm soát, sử dụng cùng budget khi chuyển arm. Nếu dùng chung pool với một lượt vừa chạy, truyền thêm --prior-ledger cho từng thư mục có model_requests.jsonl và quota_ledger.jsonl. Chỉ nên có một chiến dịch active trên cùng pool.

```powershell

python run_caro_comparison.py --gemini-env ../../FinResolve/infra/.env --slot 1 --controlled-model gemini-3.5-flash-lite --task-file reports/caro_keyonly_comparison/tasks.json --output artifacts/campaigns/caro-team-run --authorize-live --confirm-free-tier
python report_caro_comparison.py artifacts/campaigns/caro-team-run --output artifacts/campaigns/caro-team-report
```
