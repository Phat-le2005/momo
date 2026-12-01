# KHẢO SÁT NGUỒN NGHIÊN CỨU — FINRESOLVE BENCHMARK V3

> Tài liệu này tổng hợp khảo sát trực tiếp các paper, repository, tài liệu API chính thức và báo cáo sự cố thực tế phục vụ thiết kế FinResolve Benchmark V3 (truy cập ngày `2026-12-01`). Mọi thông tin chưa xác minh hoặc trả lỗi HTTP/TLS đều được ghi minh bạch là `SOURCE_UNAVAILABLE` / `UNVERIFIED`.

---

## 1. AIOpsLab — Microsoft Research
1. **Tên nghiên cứu:** *AIOpsLab: A Holistic Framework to Evaluate AI Agents for Enabling Autonomous Clouds* (arXiv:2501.06706).
2. **Tác giả / Tổ chức:** Yinfang Chen, Manish Shetty, Gagan Somashekar, Minghua Ma, Yogesh Simmhan, Jonathan Mace, Chetan Bansal, Rujia Wang, Saravan Rajmohan (Microsoft Research, UIUC, UC Berkeley, IISc).
3. **Năm công bố:** 2025.
4. **Vấn đề nghiên cứu:** Thiếu khung đánh giá chuẩn hóa, tương tác cho AgentOps xuyên suốt vòng đời sự cố đám mây (phát hiện, khoanh vùng, chẩn đoán nguyên nhân gốc, khắc phục).
5. **Phương pháp:** Hình thức hóa bài toán $\mathcal{P} = \langle \mathcal{T}, \mathcal{C}, \mathcal{S}\rangle$, tiêm lỗi động (Chaos Mesh), cung cấp Agent-Cloud Interface (ACI).
6. **Dataset / Môi trường thực nghiệm:** Microservices trên DeathStarBench + Prometheus/Jaeger/Filebeat; repo `microsoft/AIOpsLab` (`576c3f08`, MIT) gồm các problem thật như `payment_service_failure`, `payment_service_unreachable`, `cart_service_failure`, `kafka_queue_problems`, `network_delay`, `network_loss`, `no_op`, `auth_miss_mongodb`, `misconfig_app`, `pod_kill`, `loadgenerator_flood_homepage`.
7. **Cách đánh giá:** Oracle theo nhiệm vụ (Detection, Localization, RCA, Mitigation) kèm negative control `no_op`.
8. **Điểm mạnh:** Có cả 4 giai đoạn vận hành + negative control rõ ràng.
9. **Hạn chế:** Tập trung vào hạ tầng Kubernetes thay vì nghiệp vụ đối soát tài chính thương mại điện tử.
10. **Thành phần FinResolve kế thừa:** Phân tầng Detection/Localization/RCA/Mitigation, `no_op` negative control, các mẫu lỗi `payment_service_failure`, `kafka_queue_problems`, `network_delay`.
11. **Thành phần cần chuyển thể:** Ánh xạ lỗi hạ tầng microservice sang telemetry, `EventOutbox`, và dịch vụ đơn hàng/thanh toán của MiniStore.
12. **Lý do phù hợp:** Phù hợp trực tiếp cho Operations Agent, Continuous Monitoring và Autonomous Recovery.

## 2. ITBench — IBM Research
1. **Tên nghiên cứu:** *ITBench: Evaluating AI Agents across Diverse Real-World IT Automation Tasks* (ICML 2025 / arXiv:2502.05352).
2. **Tác giả / Tổ chức:** Saurabh Jha, Rohan R. Arora, Yuji Watanabe, Takumi Yanagawa, Yinfang Chen và cộng sự (IBM Research).
3. **Năm công bố:** 2025.
4. **Vấn đề nghiên cứu:** Đánh giá AI Agent trong các tác vụ tự động hóa IT thực tế trên 3 trụ cột SRE, CISO và FinOps.
5. **Phương pháp:** Môi trường Kubernetes sandbox kèm stack quan sát đầy đủ (Prometheus, ClickHouse, OpenSearch, Jaeger/OpenTelemetry).
6. **Dataset / Môi trường thực nghiệm:** Repo `itbench-hub/ITBench` (`114f1789`, Apache-2.0) và `ITBench-Lite` trên Hugging Face; có kịch bản tiêu biểu như *"High error rate on service checkout"* và lỗi đa thành phần.
7. **Cách đánh giá:** Đánh giá RCA và khắc phục trên trạng thái hệ thống; paper ghi nhận các mô hình tiên tiến chỉ đạt 13.8% trên SRE.
8. **Điểm mạnh:** Kịch bản đa thành phần thực tế, có tính tương quan sự cố cao.
9. **Hạn chế:** Đòi hỏi cụm Kubernetes nặng để chạy nguyên bản.
10. **Thành phần FinResolve kế thừa:** Tương quan sự cố đa thành phần, lỗi checkout/order-service và khoanh vùng dependency.
11. **Thành phần cần chuyển thể:** Chuyển kịch bản SRE đa dịch vụ sang tương quan Finance–Operations–Monitoring trên MiniStore.
12. **Lý do phù hợp:** Phù hợp cho Multi-Agent Collaboration, Adaptive Supervisor và Open-world Incident Handling.

## 3. τ-bench & τ²-bench — Sierra Research
1. **Tên nghiên cứu:** *τ-bench* (arXiv:2406.12045, 2024) và *τ²-Bench: Evaluating Conversational Agents in a Dual-Control Environment* (arXiv:2506.07982, 2025).
2. **Tác giả / Tổ chức:** Shunyu Yao, Noah Shinn, Pedram Razavi, Karthik Narasimhan (2024); Victor Barres, Honghua Dong, Soham Ray, Xujie Si, Karthik Narasimhan (2025) — Sierra Research.
3. **Năm công bố:** 2024 / 2025.
4. **Vấn đề nghiên cứu:** Đánh giá agent tuân thủ chính sách phức tạp trong tương tác nhiều lượt có thay đổi trạng thái cơ sở dữ liệu.
5. **Phương pháp:** Môi trường retail có database động, công cụ API, tài liệu chính sách (`wiki.md`), và dual-control trong τ²-bench.
6. **Dataset / Môi trường thực nghiệm:** `sierra-research/tau-bench` (`59a200c6`, MIT, `tau_bench/envs/retail/`) và `sierra-research/tau2-bench` (`768f3d8f`, MIT).
7. **Cách đánh giá:** So sánh trạng thái DB cuối cùng với goal state + chỉ số độ ổn định $\text{pass}^k$.
8. **Điểm mạnh:** State-based evaluation độc lập với chuỗi tool gọi, đo tính nhất quán qua nhiều lần chạy.
9. **Hạn chế:** Miền telecom của τ²-bench ngoài phạm vi MiniStore; chỉ chuyển thể các mẫu retail/verification phù hợp.
10. **Thành phần FinResolve kế thừa:** State-based evaluation, policy-constrained returns/refunds/cancellations, customer disambiguation.
11. **Thành phần cần chuyển thể:** Gắn vào Policy Engine, Approval Gateway và bảng đơn hàng/hoàn tiền của FinResolve.
12. **Lý do phù hợp:** Trực tiếp phục vụ Support, Finance, Risk và Multi-domain Collaboration.

## 4. ToolSandbox — Apple AI/ML Research
1. **Tên nghiên cứu:** *ToolSandbox: A Stateful, Conversational, Interactive Evaluation Benchmark for LLM Tool Use Capabilities* (arXiv:2408.04682).
2. **Tác giả / Tổ chức:** Jiarui Lu, Thomas Holleis, Yizhe Zhang và cộng sự (Apple AI/ML Research).
3. **Năm công bố:** 2024.
4. **Vấn đề nghiên cứu:** Đánh giá sử dụng công cụ có trạng thái, phụ thuộc giữa các công cụ, thông tin thiếu và thiếu năng lực.
5. **Phương pháp:** Milestone DAG + kiểm tra chuyển trạng thái và nhận diện insufficient information.
6. **Dataset / Môi trường thực nghiệm:** `apple-aiml-research/ToolSandbox` (`c8571d78`, Apple License; `tool_sandbox/scenarios/`).
7. **Cách đánh giá:** Đánh giá theo intermediate milestones và final state, cho phép nhiều đường đi hợp lệ.
8. **Điểm mạnh:** Không ép cứng một chuỗi tool call duy nhất; tách rõ missing information và capability gap.
9. **Hạn chế:** Giấy phép Apple License hạn chế phân phối lại nguyên văn; chỉ chuyển thể phương pháp luận.
10. **Thành phần FinResolve kế thừa:** Milestone-based recovery evaluation, alternative valid paths, insufficient-information & capability-gap tests.
11. **Thành phần cần chuyển thể:** Áp dụng vào Oracle V3 (`intermediate_milestones`, `acceptable_terminal_outcomes`).
12. **Lý do phù hợp:** Phù hợp cho Autonomous Recovery và Independent Verification.

## 5. AgentBench — THUDM
1. **Tên nghiên cứu:** *AgentBench: Evaluating LLMs as Agents* (arXiv:2308.03688).
2. **Tác giả / Tổ chức:** Xiao Liu, Hao Yu và cộng sự (Tsinghua University, OSU, UC Berkeley).
3. **Năm công bố:** 2023.
4. **Vấn đề nghiên cứu:** Đánh giá năng lực ra quyết định đa bước của LLM trong môi trường tương tác.
5. **Phương pháp:** Khung đánh giá đa môi trường kèm phân loại lỗi thực thi (context limit, invalid action, task limit).
6. **Dataset / Môi trường thực nghiệm:** `THUDM/AgentBench` (Apache-2.0; `src/server/tasks/dbbench`, `webshop`).
7. **Cách đánh giá:** Tỷ lệ hoàn thành có giới hạn bước/tài nguyên + failure taxonomy.
8. **Điểm mạnh:** Phân loại lỗi hệ thống rõ ràng.
9. **Hạn chế:** Phần lớn tác vụ (OS, ALFWorld, KG) nằm ngoài miền FinResolve nên bị loại trừ.
10. **Thành phần FinResolve kế thừa:** Phân loại lỗi runtime/step-limit trong Oracle V3.
11. **Thành phần cần chuyển thể:** Áp dụng vào nhóm Safety & Fault Tolerance.
12. **Lý do phù hợp:** Chỉ kế thừa phương pháp phân loại lỗi, không nhập máy móc tác vụ ngoài miền.

## 6. Tài liệu chính thức: Stripe, AWS Transactional Outbox, Shopify Inventory
- **Stripe Docs (HTTP 200, 2026-12-01):** Chuẩn hóa quy tắc duplicate/out-of-order webhooks, idempotency parameter conflict, PaymentIntent lifecycle và pending/failed refunds (`OFFICIAL_CONTRACT_DERIVED_SYNTHETIC`, chỉ áp dụng cho luồng Stripe/sandbox tương ứng).
- **AWS Transactional Outbox (HTTP 200, 2026-12-01):** Chuẩn hóa lỗi dual-write, outbox backlog, at-least-once duplicate delivery và idempotent consumers cho `MiniStore EventOutbox`.
- **Shopify Inventory Management Docs (HTTP 200, 2026-12-01):** Chuẩn hóa trạng thái `available` / `committed` / `reserved` và điều chỉnh tồn kho khi hủy đơn/hoàn trả, ánh xạ sang `InventoryLevel`/`InventoryReservation` của MiniStore.

## 7. Báo cáo sự cố thực tế & Nguồn không khả dụng
- **AWS Post-Event Summaries & Cloudflare Blog (HTTP 200):** Chuyển thể thành kịch bản `INCIDENT_DERIVED_SYNTHETIC` (lỗi phụ thuộc dây chuyền 5xx/timeout và lỗi cấu hình gây lan truyền) với tách biệt rõ dữ kiện gốc và giả định chuyển thể.
- **Shopify Status (HTTP 200, `PARTIALLY_VERIFIED`):** Chỉ mô tả triệu chứng trễ callback checkout; không tự bịa nguyên nhân nội bộ.
- **ZaloPay v2 Overview (HTTP 200, `PARTIALLY_VERIFIED`):** Chỉ xác minh trang tổng quan; không suy đoán bảng mã lỗi.
- **MoMo v3 Docs (`HTTP 403`), VNPAY Sandbox Docs (`SSL CERTIFICATE_VERIFY_FAILED`), Olist Dataset (chưa tải về):** Đều được gắn nhãn **`SOURCE_UNAVAILABLE`** và **không** sử dụng làm ground truth hay nguồn hiệu chỉnh phân bố dữ liệu.
