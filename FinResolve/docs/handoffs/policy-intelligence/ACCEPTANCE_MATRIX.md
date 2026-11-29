# Nghiệm thu Policy Intelligence

## Bản tích hợp và hardening

Commit mã nguồn nghiệm thu cuối là `0959ab52c1eea54d9932135529f8574779116027`. Lượt PostgreSQL mới qua 14 ca liên quan, gồm binding FK, Policy Intelligence và ngân sách prompt. Trên stack LOCAL_MOCK cô lập, script acceptance ghi `FINRESOLVE_RECOVERY_COMMAND`, `causal_chain_verified=true`. Stress sau đó trả 24/24 HTTP 200 và log API, PostgreSQL không ghi deadlock. GitHub qua cả bốn job CI và Runtime Acceptance gồm Chromium. Experiment D của GitHub ghi `NATURAL_COMMERCE_WORKER`, `causal_chain_verified=false`. [FinResolve CI](https://github.com/Phat-le2005/momo/actions/runs/46283199390) · [Runtime Acceptance](https://github.com/Phat-le2005/momo/actions/runs/46283199318)

| Gate | Bằng chứng mới |
|---|---|
| Root cause runtime | Tái hiện HTTP 500 ở scan song song trên `96cab281`. API và PostgreSQL cùng ghi `DeadlockDetected`. Regression `FOR KEY SHARE NOWAIT` thất bại trên code cũ với `LockNotAvailable`, qua trên bản sửa. Sau khi đổi cả hai quota lock, 24/24 scan song song trả 200, không thấy deadlock trong cửa sổ log sau sửa. |
| Policy và guard | 43 test tập trung qua trên cây tích hợp, gồm schema và validator `get_policy`, operation theo intent khi case type chung, citation, nguồn policy tách khỏi authority, kiểm transaction ref đã yêu cầu, `ERROR` evidence và replan, approval digest, refund và recovery LOCAL_MOCK. Sau sửa luồng push, chạy lại 13 test policy, guardian và ranh giới ingest, tất cả qua. Ruff lint/format, mypy, ESLint và TypeScript đều qua. |
| Runtime mặc định | Script HTTP nguyên bản qua. Experiment D cho đơn về CONFIRMED với attribution `NATURAL_COMMERCE_WORKER`, nên lượt này chỉ `PARTIAL` cho causal recovery. |
| LOCAL_MOCK verified recovery | PASS trên stack cô lập, dùng script giữ nguyên assertion và đặt riêng nhịp Commerce Worker 60 giây để phân biệt tác động. Experiment D trả `FINRESOLVE_RECOVERY_COMMAND`, `COMMAND_EXECUTION_VERIFIED`, đơn `CONFIRMED` và causal chain verified. |
| CI hardening `4e8162e` | Cả bốn job FinResolve CI qua. Runtime Acceptance qua HTTP cross-service, kiểm tra volume và Chromium. Artifact CI ghi Experiment D `PARTIAL`, đơn `CONFIRMED` do `NATURAL_COMMERCE_WORKER`. [FinResolve CI](https://github.com/Phat-le2005/momo/actions/runs/46255575403) · [Runtime Acceptance](https://github.com/Phat-le2005/momo/actions/runs/46255575405) |
| Tích hợp lại với main `e89a728` tại `e818044de3f96949bf0d1b62ef37be2ee76d85a9` | 43 test tập trung trên PostgreSQL 17 mới qua cho Policy Intelligence, AI Core, Guardian và Agent Console. Ruff, mypy, ESLint và TypeScript qua. Runtime Acceptance qua, Experiment D ghi `NATURAL_COMMERCE_WORKER` và `causal_chain_verified=false`. CI phát hiện một regression ngân sách prompt, xem dòng kế tiếp. [FinResolve CI](https://github.com/Phat-le2005/momo/actions/runs/46281733692) · [Runtime Acceptance](https://github.com/Phat-le2005/momo/actions/runs/46281733718) |
| Ngân sách prompt | Prompt fixture trên cây tích hợp dài 9.074 ký tự, vượt ngưỡng 9.000 của test baseline. Bản sửa giảm trần mỗi chuỗi payload xuống 300 ký tự và dùng cùng giới hạn cho tiêu đề, hướng dẫn policy. Ca compaction và Ruff đã qua sau sửa. [CI mới nhất của nhánh](https://github.com/Phat-le2005/momo/actions?query=branch%3Afeat%2Fpolicy-intelligence) |
| Runtime sau tích hợp Signature Experience | Stress tái hiện deadlock giữa binding và case trên `7293d6c`. Kiểm thử PostgreSQL giữ case trong một giao dịch và binding trong giao dịch scan, xác minh `KEY SHARE NOWAIT` phục vụ FK của recovery command. Khóa cũ trả `LockNotAvailable`. Sửa lock binding, giữ kiểm epoch, lease và serialization. [FinResolve CI trên `7293d6c`](https://github.com/Phat-le2005/momo/actions/runs/46282180415) · [Runtime lần đầu](https://github.com/Phat-le2005/momo/actions/runs/46282180494/attempts/1) · [Runtime chạy lại](https://github.com/Phat-le2005/momo/actions/runs/46282180494/attempts/2) |
| CI baseline | `e351e6f` đã qua Runtime Acceptance. FinResolve CI của cùng SHA dừng ở Ruff format trên bốn file, gồm runtime, read tools, tool contracts và test benchmark; bản tích hợp chỉ format các file liên quan này. [CI baseline](https://github.com/Phat-le2005/momo/actions/runs/46251438674) · [Runtime baseline](https://github.com/Phat-le2005/momo/actions/runs/46251438717) |
| Live AI | NOT_VERIFIED. Không có Gemini được cấu hình trong môi trường FinResolve đã kiểm tra. |
| UI | CasesWorkspace đã tích hợp với Signature Experience qua main `e89a728`. Panel riêng trong Agent Console và IncidentDetailDrawer chưa được triển khai. |

Xem kết quả CI mới tại [workflows của nhánh hardening](https://github.com/Phat-le2005/momo/actions?query=branch%3Afeat%2Fpolicy-intelligence). Không chạy lại so sánh benchmark. Số liệu dưới đây chỉ đo retrieval trên tập fixture phát triển.

## Bằng chứng P0 trước tích hợp

Kiểm thử đích chạy với PostgreSQL 17 local có database riêng và mode `DEMO_RULES`. Không cần rebuild stack hoặc gọi API thanh toán. Test fixture đánh giá lookup và các rào chắn cụ thể. Chưa đánh giá chất lượng quyết định trên tập hold-out.

| Gate | Kết quả | Bằng chứng |
|---|---|---|
| Corpus | PASS | 60 records, 59 IDs, 33 MoMo, 40 nguồn. Loader từ chối bản ghi đổi authority và giữ snapshot đã nạp. |
| Scoped retrieval | PASS trong phạm vi fixture | Nguồn, provider, product, method, actor, môi trường, thời gian và conflict có phép thử. Scope case xuyên session bị từ chối ở API. |
| Agent grounding | PASS với `DEMO_RULES` | Cùng case VNPAY và HTTP transport giả lập. Khi planner có policy, chọn kiểm IPN qua đối soát. Khi planner thiếu phần lookup, quay về nhánh yêu cầu chứng cứ chung. Không có ActionProposal và citation giả bị loại. |
| Recovery compatibility | PASS trong regression | Prompt 14 planner, chu trình recovery LOCAL_MOCK, kiểm approval/digest và luật refund hiện hữu. Phiên bản authority do backend quyết định. |
| Case trace | PASS trên feature branch | Lookup và citation lưu trong chính run, endpoint Case truy xuất được. Smoke Chromium dùng Next.js với API fixture sinh bằng resolver thật và xác minh hai nguồn Lazada, citation và link. Workspace nhánh Signature Experience cần nghiệm thu lại khi tích hợp. |
| Live model | NOT_VERIFIED | Không gọi dịch vụ LLM trong lượt này. |
| Legal review | NOT_READY | Catalog metadata, ngoài luồng quyết định thực thi. |
| Provider live | Ngoài phạm vi | Không gọi lại PAY, IPN, QueryDR hay Refund. Các demo MoMo và ngoại lệ VNPAY trong lượt này là fixture. |

Lượt regression mục tiêu gồm `test_policy_intelligence.py`, `test_ai_core_prompt02.py`, `test_policy_execution_prompt03.py` và `test_prompt14_open_world_guardian.py`: **44 passed**. Đã đổi assertion cũ từ ba observed facts thành hai observed facts và một policy observation trong nhóm `HYPOTHESIS`. Đường chạy vẫn đề xuất đồng bộ LOCAL_MOCK qua approval, không xác nhận đơn trực tiếp trong Agent. Sau khi bỏ query khỏi trace lưu lại, chạy lại sáu test policy và ca đồng bộ LOCAL_MOCK, **7 passed**. Ruff, mypy và frontend ESLint/typecheck đạt.

## Đo truy xuất offline

| Variant | Tham chiếu đúng tìm được | Ca đưa tài liệu bị cấm vào kết quả áp dụng | p95 lookup |
|---|---:|---:|---:|
| B0 legacy IDs | 0/48 | 0/47 | 0,325 ms |
| B1 lexical cùng corpus | 32/48 | 11/47 | 4,189 ms |
| B2 có scope | 48/48 | 0/47 | 1,095 ms |

Mẫu gồm 47 lookup trong tập 48 ca. Ca truy cập khác merchant được xử lý ở lớp authorization và được kiểm qua API, ngoài mẫu retrieval. B0 chỉ đối chiếu literal ID mới với ID cũ. Chỉ số 0 không đánh giá tư vấn hoặc rào chắn hiện hữu. B1 giả định kết quả lexical dùng trực tiếp để đo nguy cơ. B2 chỉ tính sai ở lane áp dụng. Đây là kết quả đo một lần trên Windows, registry đã nạp, có cache token của corpus. Xem [benchmark.json](benchmark.json). Lượt so sánh chưa đo token của live model hay chất lượng trên dữ liệu ngoài fixture.

**Kết luận** P0 đủ để review bằng demo giới hạn trên feature branch. Policy Library, kiểm thử cây Signature Experience tích hợp và đánh giá live model vẫn mở.
