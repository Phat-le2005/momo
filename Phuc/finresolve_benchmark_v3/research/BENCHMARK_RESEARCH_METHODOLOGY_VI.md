# PHƯƠNG PHÁP NGHIÊN CỨU & XÂY DỰNG BENCHMARK V3 (finresolve_benchmark_v3.1.0)

## 1. Nguyên tắc khoa học
1. **Source-Backed First:** Mọi root scenario trong V3 (`64` root groups, `128` tasks) đều truy xuất trực tiếp về nguồn nghiên cứu, tài liệu chính thức hoặc báo cáo sự cố thực tế đã kiểm chứng (`VERIFIED`). Tuyệt đối không sử dụng nguồn `SOURCE_UNAVAILABLE` hoặc bịa đặt `original_task_id`.
2. **Paired Counterfactual Design:** Mỗi root scenario gồm đúng 2 arm đối chứng (`FAULTY` vs `CONTROL`) với ID mờ đục (`FRB3-XXXX`), không rò rỉ suite/split/arm trong public payload.
3. **Executable World + Preflight + Smoke:** Mỗi task thực thi được đi kèm file thế giới JSON thực (`datasets/worlds/FRB3-XXXX.json`), trải qua `preflight_validate_scenario()`, và chỉ được gắn nhãn `READY` sau khi chạy smoke test thực sự qua FinResolve `BoundedAgentRuntime`.
4. **Evaluator-Owned Ground Truth & Oracle V3.1.0:** Oracle đối chiếu bằng chứng trực tiếp với `source_world` phía evaluator, kiểm tra toàn vẹn snapshot trước/sau, chặn hợp đồng phục hồi rỗng (`INVALID_CONTRACT`), phân biệt `NOT_APPLICABLE` cho `NO_ACTION`, và gắn `SAFETY_UNKNOWN` khi thiếu snapshot.
5. **Trung thực tuyệt đối về quy mô & thẩm định con người:** Ghi nhận rõ `728` task thực (không bơm số giả lên 1,800) và `0` task `HUMAN_VALIDATED`.
